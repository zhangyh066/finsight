from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.finsight.company_store import CompanyRepository
from app.finsight.comparison import compare_assertions, compare_items, extract_assertions
from app.finsight.models import AnalysisResult, NumericAssertion, ResearchBoardRequest, ResearchRunRequest
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore
from app.services.deduplication import content_fingerprint


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)


def record(url="http://finance.eastmoney.com/a/1.html", content="宁德时代2026年营收增长，回购金额为68亿元。", title=None):
    return parse_stock_news_item({
        "新闻标题": title or content,
        "新闻内容": content,
        "发布时间": "2026-12-08 09:30:00",
        "文章来源": "证券时报",
        "新闻链接": url,
    }, "300750", NOW)


def analysis(news, answer="积极", decision="auto"):
    return AnalysisResult(
        analysis_id="a" * 32,
        news_id=news.news_id,
        task="emotion",
        status="completed",
        answer=answer,
        confidence=0.95,
        decision=decision,
        request_id="r" * 32,
        raw_response={},
        input_hash=content_fingerprint(news.title),
        input_scope="title",
        retrieved_at=NOW,
    )


def assertion(**changes):
    values = {
        "subject": "宁德时代",
        "metric": "revenue",
        "value": "68",
        "unit": "亿元",
        "period": "2026",
        "evidence_id": "news:a:article",
        "quote_start": 0,
        "quote_end": 10,
        "published_at": NOW,
    }
    values.update(changes)
    return NumericAssertion(**values)


def test_comparison_distinguishes_rounding_conflict_period_subject_unit_and_revision():
    same = compare_assertions(assertion(value="10000", unit="元"), assertion(value="0.0001", unit="亿元"))
    assert same.kind == "same"
    rounded = compare_assertions(assertion(value="68.1"), assertion(value="68"))
    assert rounded.kind == "rounded_match"
    conflict = compare_assertions(assertion(value="68"), assertion(value="67"))
    assert conflict.kind == "numeric_conflict"
    period = compare_assertions(assertion(), assertion(period="2025"))
    assert period.kind == "period_mismatch"
    subject = compare_assertions(assertion(), assertion(subject="平安银行"))
    assert subject.kind == "subject_mismatch"
    unit = compare_assertions(assertion(), assertion(unit="%"))
    assert unit.kind == "unit_mismatch"
    revision = compare_assertions(assertion(value="67"), assertion(value="68", revision_hint=True))
    assert revision.kind == "revision"
    incomparable = compare_assertions(assertion(), assertion(period=None))
    assert incomparable.kind == "incomparable"
    unknown = compare_assertions(assertion(subject="unknown"), assertion(subject="unknown"))
    assert unknown.kind == "incomparable"


def test_buyback_amount_ignores_adjacent_share_count_and_percentage(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    item = record(content="宁德时代：累计回购2615.93万股，占总股本的0.5933%，成交总金额约68.1亿元。")
    store.upsert(item)
    association = companies.associate(company, item, NOW)
    assertions = extract_assertions(company, association)
    buyback = next(item for item in assertions if item.metric == "buyback_amount")
    assert buyback.value == "68.1"
    assert buyback.unit == "亿元"


@settings(max_examples=20)
@given(
    left_period=st.sampled_from(["2024", "2025", "2026", None]),
    right_period=st.sampled_from(["2024", "2025", "2026", None]),
    left_subject=st.sampled_from(["宁德时代", "平安银行"]),
    right_subject=st.sampled_from(["宁德时代", "平安银行"]),
)
def test_comparison_never_calls_different_periods_or_subjects_direct_conflicts(
    left_period, right_period, left_subject, right_subject
):
    result = compare_assertions(
        assertion(period=left_period, subject=left_subject),
        assertion(period=right_period, subject=right_subject),
    )
    if left_period != right_period or left_period is None or right_period is None:
        assert result.kind != "numeric_conflict"
    if left_subject != right_subject:
        assert result.kind == "subject_mismatch"


def test_board_uses_exact_claims_and_snapshot_does_not_change_with_new_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    first = record()
    store.upsert(first)
    store.save_analysis(analysis(first))
    companies.associate(company, first, NOW)
    service = FinSightResearchBoardService(store, companies)
    board = service.generate(ResearchBoardRequest(stock_code="300750", question="宁德时代近期真的在变好吗？"))
    assert board.status == "partial"
    assert board.claims
    claim = board.claims[0]
    assert claim.support_status.value == "supported"
    article = next(item for item in board.evidence if item.kind == "news_article")
    assert article.text[claim.quote_start:claim.quote_end] == claim.value
    assert board.perspectives[claim.claim_id] == "positive"
    assert all(item.kind != "news_analysis" or item.source == "FinCUGE" for item in board.evidence)
    assert board.unknowns == []
    snapshot = service.get(board.board_id).model_dump_json()
    second = record(url="http://finance.eastmoney.com/a/2.html", content="宁德时代2026年市场份额下滑。")
    store.upsert(second)
    companies.associate(company, second, NOW + timedelta(days=1))
    assert service.get(board.board_id).model_dump_json() == snapshot


def test_negative_material_does_not_create_positive_balance(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    negative = record(content="宁德时代2026年市场份额持续下滑。")
    store.upsert(negative)
    store.save_analysis(analysis(negative, answer="消极"))
    companies.associate(company, negative, NOW)
    board = FinSightResearchBoardService(store, companies).generate(
        ResearchBoardRequest(stock_code="300750", question="宁德时代近期怎么样？")
    )
    assert set(board.perspectives.values()) == {"pressure"}
    assert all(claim.predicate != "positive_source_expression" for claim in board.claims)


def test_upstream_only_material_does_not_support_company_claim(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    unrelated = record(content="其他公司2026年营收增长。")
    store.upsert(unrelated)
    association = companies.associate(company, unrelated, NOW)
    assert association.match_type == "upstream_only"
    board = FinSightResearchBoardService(store, companies).generate(
        ResearchBoardRequest(stock_code="300750", question="宁德时代近期怎么样？")
    )
    assert board.status == "missing"
    assert board.claims == []
    assert board.coverage["upstream_only_count"] == 1


def test_research_api_creates_and_replays_board(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    item = record()
    store.upsert(item)
    store.save_analysis(analysis(item))
    companies.associate(company, item, NOW)
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), companies=companies))
    client = TestClient(app)
    response = client.post("/api/finsight/research/board", json={
        "stock_code": "300750", "question": "宁德时代近期怎么样？", "limit": 5,
    })
    assert response.status_code == 200
    board_id = response.json()["board_id"]
    replay = client.get(f"/api/finsight/research/boards/{board_id}")
    assert replay.status_code == 200
    assert replay.json() == response.json()
    assert client.post("/api/finsight/research/board", json={
        "stock_code": "000001", "question": "平安银行怎么样？"
    }).status_code == 404


def test_compare_endpoint_never_compares_article_with_itself(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    item = record()
    store.upsert(item)
    companies.associate(company, item, NOW)
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), companies=companies))
    client = TestClient(app)
    same = client.post("/api/finsight/research/compare", json={
        "left_news_id": item.news_id, "right_news_id": item.news_id,
    })
    assert same.status_code == 422
    second = record(url="http://finance.eastmoney.com/a/2.html", content="宁德时代2026年营收为67亿元。")
    store.upsert(second)
    companies.associate(company, second, NOW)
    response = client.post("/api/finsight/research/compare", json={
        "left_news_id": item.news_id, "right_news_id": second.news_id,
    })
    assert response.status_code == 200
    assert response.json()["comparisons"]
    assert all(
        comparison["left"]["evidence_id"] != comparison["right"]["evidence_id"]
        for comparison in response.json()["comparisons"]
    )


def test_board_excludes_market_roundups_and_mentions_by_default(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    materials = [
        record(
            url="http://finance.eastmoney.com/a/company.html",
            title="宁德时代完成新合作备案",
            content="宁德时代完成新合作备案。",
        ),
        record(
            url="http://finance.eastmoney.com/a/roundup.html",
            title="6只个股大宗交易超5000万元",
            content="宁德时代盘后交易额为3507.89万元，其他公司也发生交易。",
        ),
        record(
            url="http://finance.eastmoney.com/a/mention.html",
            title="锂电行业每日动态",
            content="行业动态中提及宁德时代，但没有具体公司事件。",
        ),
    ]
    for item in materials:
        store.upsert(item)
        store.save_analysis(analysis(item))
        companies.associate(company, item, NOW)
    service = FinSightResearchBoardService(store, companies)

    focused = service.generate(ResearchBoardRequest(stock_code="300750", question="公司研究"))
    assert focused.coverage["direct_candidate_count"] == 3
    assert focused.coverage["direct_material_count"] == 1
    assert focused.coverage["excluded_market_roundup_count"] == 1
    assert focused.coverage["excluded_mention_count"] == 1
    assert len(focused.claims) == 1
    assert focused.claims[0].value == "宁德时代完成新合作备案"

    included = service.generate(ResearchBoardRequest(
        stock_code="300750", question="公司研究", include_low_relevance=True,
    ))
    assert included.coverage["direct_material_count"] == 3
    assert included.coverage["included_low_relevance_count"] == 2
    assert included.coverage["excluded_low_relevance_count"] == 0
    assert included.input_manifest_hash != focused.input_manifest_hash


def test_board_explains_when_all_materials_are_low_relevance(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    item = record(
        title="10股获融资客大手笔净买入",
        content="宁德时代出现在多股融资交易汇总中。",
    )
    store.upsert(item)
    companies.associate(company, item, NOW)
    board = FinSightResearchBoardService(store, companies).generate(
        ResearchBoardRequest(stock_code="300750", question="公司研究")
    )
    assert board.status == "missing"
    assert board.claims == []
    assert board.coverage["excluded_market_roundup_count"] == 1
    assert {claim.predicate for claim in board.unknowns} >= {"research_relevance"}
    assert "direct_company_materials" not in {claim.predicate for claim in board.unknowns}


def test_time_cutoff_and_snapshot_diff_api_only_compare_saved_evidence(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    older = record(
        url="http://finance.eastmoney.com/a/old.html",
        title="宁德时代早期合作备案",
        content="宁德时代早期合作备案。",
    ).model_copy(update={"published_at": datetime(2026, 12, 1, 1, tzinfo=timezone.utc)})
    newer = record(
        url="http://finance.eastmoney.com/a/new.html",
        title="宁德时代后续产能下降",
        content="宁德时代后续产能下降。",
    )
    for item in (older, newer):
        store.upsert(item)
        companies.associate(company, item, NOW)
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), companies=companies))
    client = TestClient(app)

    cutoff = "2026-12-03T15:59:59.999Z"
    before_response = client.post("/api/finsight/research/board", json={
        "stock_code": "300750", "question": "截至指定日期能看到什么",
        "published_before": cutoff,
    })
    assert before_response.status_code == 200
    before = before_response.json()
    assert before["coverage"]["published_before"] == "2026-12-03T15:59:59.999000+00:00"
    assert before["coverage"]["time_filter_basis"] == "source_published_at"
    assert before["coverage"]["direct_candidate_count"] == 1
    assert before["coverage"]["excluded_by_time_filter_count"] == 1
    before_articles = [item for item in before["evidence"] if item["kind"] == "news_article"]
    assert [item["value"]["news_id"] for item in before_articles] == [older.news_id]

    after_response = client.post("/api/finsight/research/board", json={
        "stock_code": "300750", "question": "截至指定日期能看到什么",
        "published_before": "2026-12-09T15:59:59.999Z",
    })
    after = after_response.json()
    assert after["coverage"]["direct_candidate_count"] == 2
    snapshots = client.get("/api/finsight/research/boards", params={"stock_code": "300750"})
    assert snapshots.status_code == 200
    assert [item["board_id"] for item in snapshots.json()] == [after["board_id"], before["board_id"]]

    comparison = client.post("/api/finsight/research/boards/compare", json={
        "before_board_id": before["board_id"], "after_board_id": after["board_id"],
    })
    assert comparison.status_code == 200
    diff = comparison.json()
    assert diff["changes_detected"] is True
    assert [item["value"]["news_id"] for item in diff["added_materials"]] == [newer.news_id]
    assert diff["removed_materials"] == []
    assert diff["changed_materials"] == []
    assert diff["unchanged_material_count"] == 1
    assert any("不判断企业事实" in item for item in diff["limitations"])
    reversed_comparison = client.post("/api/finsight/research/boards/compare", json={
        "before_board_id": after["board_id"], "after_board_id": before["board_id"],
    })
    assert reversed_comparison.status_code == 422


def test_snapshot_diff_marks_same_news_content_revision_without_claiming_fact_reversal(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    original = record()
    store.upsert(original)
    companies.associate(company, original, NOW)
    service = FinSightResearchBoardService(store, companies)
    before = service.generate(ResearchBoardRequest(stock_code="300750", question="版本对照"))
    changed = original.model_copy(update={
        "title": "宁德时代2026年营收增长，回购金额为67亿元。",
        "content": "宁德时代2026年营收增长，回购金额为67亿元。",
        "content_hash": "d" * 64,
    })
    store.upsert(changed)
    after = service.generate(ResearchBoardRequest(stock_code="300750", question="版本对照"))

    diff = service.compare_snapshots(before.board_id, after.board_id)
    assert diff.added_materials == []
    assert diff.removed_materials == []
    assert len(diff.changed_materials) == 1
    revision = diff.changed_materials[0]
    assert revision.evidence_id == f"{original.news_id}:article"
    assert "68亿元" in revision.before.text
    assert "67亿元" in revision.after.text
    assert diff.added_claims and diff.removed_claims
    assert all("推翻" not in claim.predicate for claim in diff.added_claims)


def test_snapshot_diff_rejects_same_board_and_different_company(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    catl = companies.register("300750", "宁德时代")
    pingan = companies.register("000001", "平安银行")
    for company, name in ((catl, "宁德时代"), (pingan, "平安银行")):
        item = record(
            url=f"http://finance.eastmoney.com/a/{company.stock_code}.html",
            title=f"{name}经营材料",
            content=f"{name}经营材料。",
        )
        store.upsert(item)
        companies.associate(company, item, NOW)
    service = FinSightResearchBoardService(store, companies)
    catl_board = service.generate(ResearchBoardRequest(stock_code="300750", question="公司研究"))
    pingan_board = service.generate(ResearchBoardRequest(stock_code="000001", question="公司研究"))
    with pytest.raises(ValueError, match="两个不同"):
        service.compare_snapshots(catl_board.board_id, catl_board.board_id)
    with pytest.raises(ValueError, match="同一企业"):
        service.compare_snapshots(catl_board.board_id, pingan_board.board_id)


def test_board_deduplicates_identical_titles_before_applying_limit(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    first = record(url="http://finance.eastmoney.com/a/unique-1.html", title="宁德时代完成新合作备案")
    second = record(url="http://finance.eastmoney.com/a/unique-2.html", title="宁德时代完成新合作备案", content="宁德时代完成新合作备案，另一来源提供不同摘要。")
    third = record(url="http://finance.eastmoney.com/a/unique-3.html", title="宁德时代发布另一项进展")
    for item in (first, second, third):
        store.upsert(item)
        companies.associate(company, item, NOW)
    service = FinSightResearchBoardService(store, companies)
    request = ResearchBoardRequest(stock_code="300750", question="近期新闻", limit=2)
    assert len(service.selected_news_ids(request)) == 2
    board = service.generate(request)
    assert board.coverage["direct_material_count"] == 2
    assert board.coverage["duplicate_title_count"] == 1
    assert len({item.title for item in board.evidence if item.kind == "news_article"}) == 2


def test_research_request_defaults_to_one_hundred_and_rejects_larger_batches():
    board = ResearchBoardRequest(stock_code="300750", question="近期新闻")
    run = ResearchRunRequest(stock_code="300750", question="近期新闻")
    assert board.limit == 100
    assert run.limit == 100
    with pytest.raises(ValueError):
        ResearchBoardRequest(stock_code="300750", question="近期新闻", limit=101)

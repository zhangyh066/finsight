from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.finsight.company_store import CompanyRepository
from app.finsight.comparison import compare_assertions, compare_items, extract_assertions
from app.finsight.models import AnalysisResult, NumericAssertion, ResearchBoardRequest
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore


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
        input_hash=news.content_hash,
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
    assert board.unknowns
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

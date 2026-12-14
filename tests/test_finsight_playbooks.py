import json
from datetime import datetime, timedelta, timezone

import pytest

from app.finsight.artifact import build_artifact_html
from app.finsight.cninfo_disclosure import parse_cninfo_item, with_pdf_content
from app.finsight.company_store import CompanyRepository
from app.finsight.models import (
    CompanyCollectionBatch,
    ResearchRunRequest,
)
from app.finsight.playbooks import ResearchPlaybookPlanner, clean_topic, cutoff
from app.finsight.policy_research import PolicyResearchService
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.research_project import ResearchProjectService
from app.finsight.research_run import ResearchRunService
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore
from app.finsight.agent_store import AgentRepository


NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)


def request(**changes):
    values = {
        "stock_code": "300750",
        "company_name": "宁德时代",
        "question": "宁德时代近期经营怎么样？",
    }
    values.update(changes)
    return ResearchRunRequest(**values)


def test_company_rule_does_not_call_model():
    class NoModel:
        def base_generate(self, *_args):
            raise AssertionError("明确公司研究不应调用模型")

    decision = ResearchPlaybookPlanner(NoModel()).plan(request())
    assert decision.request.playbook == "company_event_review"
    assert decision.method == "rules"


def test_two_dates_compile_to_period_comparison_with_inclusive_cutoffs():
    decision = ResearchPlaybookPlanner().plan(request(
        question="对比宁德时代2026年12月1日和2026年12月3日的材料变化"
    ))
    assert decision.request.playbook == "period_comparison"
    assert decision.request.period_before == cutoff("2026-12-01")
    assert decision.request.period_after == cutoff("2026-12-03")
    assert decision.request.period_before < decision.request.period_after


def test_policy_rule_allows_empty_company_and_keeps_literal_topic():
    decision = ResearchPlaybookPlanner().plan(request(
        stock_code="",
        company_name=None,
        question="最近有哪些财政政策官方材料？",
    ))
    assert decision.request.playbook == "policy_tracking"
    assert decision.request.policy_topic == "财政政策"
    assert decision.request.stock_code == ""


def test_model_only_supplies_validated_playbook_parameters():
    class Adapter:
        def base_generate(self, messages, max_new_tokens):
            assert max_new_tokens == 256
            return {"text": json.dumps({
                "playbook": "period_comparison",
                "stock_code": "300750",
                "company_name": "宁德时代",
                "period_before": "2025-12-31",
                "period_after": "2026-12-14",
                "needs_clarification": False,
                "reason": "两期比较",
            })}

    decision = ResearchPlaybookPlanner(Adapter(), entity_aliases={"宁德时代": "300750"}).plan(request(question="比较宁德时代今年和去年"))
    assert decision.method == "qwen3_base"
    assert decision.request.playbook == "period_comparison"
    assert decision.request.period_before == cutoff("2025-12-31")
    assert decision.request.period_after == cutoff("2026-12-14")


def test_model_unknown_company_and_invalid_json_are_rejected():
    class UnknownCompany:
        def base_generate(self, *_args, **_kwargs):
            return {"text": json.dumps({
                "playbook": "company_event_review",
                "stock_code": "600519",
                "company_name": "贵州茅台",
                "needs_clarification": False,
            })}

    with pytest.raises(ValueError, match="不存在的企业代码"):
        ResearchPlaybookPlanner(UnknownCompany()).plan(request(question="分析一下这家公司", stock_code="", company_name=None))

    class InvalidJson:
        def base_generate(self, *_args):
            return {"text": "not-json"}

    with pytest.raises(ValueError, match="解析失败"):
        ResearchPlaybookPlanner(InvalidJson()).plan(request(question="分析一下这家公司", stock_code="", company_name=None))


def seed_company_records(store, companies):
    company = companies.register("300750", "宁德时代")
    for index, date in enumerate(("2026-12-01 09:30:00", "2026-12-03 09:30:00")):
        record = parse_stock_news_item({
            "新闻标题": f"宁德时代第{index}项合作备案",
            "新闻内容": f"宁德时代第{index}项合作备案。",
            "发布时间": date,
            "文章来源": "证券时报",
            "新闻链接": f"https://finance.eastmoney.com/a/playbook-{index}.html",
        }, "300750", NOW + timedelta(days=index))
        store.upsert(record)
        companies.associate(company, record, NOW)


def test_period_execution_returns_two_snapshots_and_real_diff(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    seed_company_records(store, companies)
    service = ResearchRunService(
        store,
        companies,
        FinSightResearchBoardService(store, companies),
        collector=lambda *_args: None,
    )
    _, _, after, extras = service._research(request(
        playbook="period_comparison",
        period_before=cutoff("2026-12-02"),
        period_after=cutoff("2026-12-04"),
    ))
    assert after.coverage["direct_material_count"] == 2
    assert extras["comparison_board"].coverage["direct_material_count"] == 1
    assert len(extras["comparison"].added_materials) == 1
    assert extras["comparison"].removed_materials == []


def seed_policy_records(store):
    official = parse_cninfo_item({
        "简称": "财政部",
        "公告标题": "财政政策执行公告",
        "公告时间": "2026-12-01 09:30:00",
        "公告链接": (
            "http://www.cninfo.com.cn/new/disclosure/detail?stockCode=300750"
            "&announcementId=1225722915&orgId=GD165627&announcementTime=2026-12-01 09:30:00"
        ),
    }, NOW)
    store.upsert(with_pdf_content(official, "财政部发布财政政策执行公告。"))
    payload = """<rss version="2.0"><channel><item><title>媒体解读财政政策</title>
    <link>https://www.stats.gov.cn/policy-media</link><pubDate>2026-12-01 09:30:00</pubDate>
    <description>媒体解读财政政策。</description></item></channel></rss>""".encode()
    media, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    store.upsert(media[0].model_copy(update={"source_type": "financial_media"}))


def test_policy_tracks_only_official_materials_and_preserves_unknowns(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    seed_policy_records(store)
    result = PolicyResearchService(store).generate(request(
        stock_code="",
        playbook="policy_tracking",
        policy_topic="财政政策",
    ))
    assert result.coverage["material_count"] == 1
    assert result.coverage["excluded_media_count"] == 1
    assert len(result.evidence) == 1
    assert result.evidence[0].value["source_type"] == "exchange_disclosure"
    assert {claim.predicate for claim in result.unknowns} >= {
        "media_interpretation_separated", "policy_impact_unknown",
    }
    missing = PolicyResearchService(store).generate(request(
        stock_code="", playbook="policy_tracking", policy_topic="不存在的政策主题",
    ))
    assert missing.status == "missing"
    assert missing.evidence == []


def test_policy_run_and_artifact_stay_replayable(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    seed_policy_records(store)
    companies = CompanyRepository(store)
    runs = ResearchRunService(
        store,
        companies,
        FinSightResearchBoardService(store, companies),
        collector=lambda *_args: None,
        step_runner=lambda step: (
            {
                "runs": [], "stopped_early": False,
                "analysis_stats": {
                    "fully_analyzed_news_count": 1, "news_total": 1,
                    "unanalyzed_news_count": 0, "partially_analyzed_news_count": 0,
                },
            } if step.name == "analysis" else {"status": {"n_documents": 1, "current": True}}
        ),
        scheduler=lambda target: target(),
    )
    run = runs.start(request(
        stock_code="",
        playbook="policy_tracking",
        policy_topic="财政政策",
        question="最近有哪些财政政策官方材料？",
    ))
    assert run.policy_result is not None
    assert run.board is None
    projects = ResearchProjectService(store, runs, runs.board_service, AgentRepository(store))
    artifact = projects.create_artifact(run.run_id)
    assert "政策追踪" in artifact.artifact.title
    html = build_artifact_html(run)
    assert "财政政策" in html
    assert "<script" not in html
    assert projects.get(run.run_id).boards == []


def test_model_period_dates_are_normalized_chronologically_without_changing_facts():
    class Adapter:
        def base_generate(self, *_args, **_kwargs):
            return {"text": json.dumps({
                "playbook": "period_comparison",
                "stock_code": "300750",
                "company_name": "宁德时代",
                "period_before": "2026-12-14",
                "period_after": "2025-12-14",
                "needs_clarification": False,
            })}

    decision = ResearchPlaybookPlanner(Adapter(), entity_aliases={"宁德时代": "300750"}).plan(request(question="比较宁德时代今年和去年"))
    assert decision.request.period_before == cutoff("2025-12-14")
    assert decision.request.period_after == cutoff("2026-12-14")


def test_policy_topic_normalizes_institution_without_inventing_keywords():
    assert clean_topic("国家统计局近期有哪些政策材料？") == "国家统计局"
    assert clean_topic("最近有哪些财政政策官方材料？") == "财政政策"
    assert clean_topic("央行降准政策有哪些后续？") == "央行降准政策"

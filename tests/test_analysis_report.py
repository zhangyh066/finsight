import hashlib
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.orchestrator import ResearchOrchestrator
from app.schemas import (
    DataStatus,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    SourceType,
)
from app.services.company_resolver import CompanyResolver
from app.services.coverage import SourceCoverageService
from app.services.news import NewsService
from app.services.relations import MaterialRelationService
from app.services.validation import validate_report_citations


BASE_TIME = datetime(2026, 3, 10, 8, tzinfo=timezone.utc)
RAW_COMPANY = {
    "stkcd": "300750",
    "company_name": "宁德时代",
    "industry_code": "C",
    "industry_category": "制造业",
    "list_date": "2018-06-11",
    "panel": [
        {
            "year": 2024,
            "revenue": 100.0,
            "net_income": 10.0,
            "roe": 0.10,
            "roa": 0.05,
            "leverage": 0.65,
            "current_ratio": 1.6,
            "gross_margin": 0.20,
            "ocf": 8.0,
        },
        {
            "year": 2025,
            "revenue": 120.0,
            "net_income": 12.0,
            "roe": 0.12,
            "roa": 0.06,
            "leverage": 0.60,
            "current_ratio": 1.5,
            "gross_margin": 0.22,
            "ocf": 10.0,
        },
    ],
}


class FakeEFDW:
    def get_company(self, stock_code):
        return RAW_COMPANY

    def resolve_name(self, name):
        return {
            "raw_name": name,
            "stkcd": "300750",
            "match_type": "Current Exact Match",
            "score": 1.0,
        }


class EmptyDocuments:
    def search(self, query, top_k, company_id=None):
        return []


def make_record(
    suffix,
    emotion="积极",
    source_type=SourceType.company_official,
    source_group="source_group:catl_official",
    text="宁德时代年度报告，营收100亿元。",
    days=0,
):
    url = f"https://example.com/{suffix}"
    article = NewsArticle(
        news_id=hashlib.sha256(f"{url}|{text}".encode()).hexdigest()[:24],
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title=f"宁德时代年度报告-{suffix}",
        text=text,
        source=f"来源-{suffix}",
        source_type=source_type,
        source_group_id=source_group,
        source_locator=url,
        published_at=BASE_TIME + timedelta(days=days),
        url=url,
    )

    def result(task):
        answer = emotion if task == "emotion" else "测试"
        return FinCUGEResult(
            task=task,
            answer=answer,
            decision="hint",
            decision_reason="test",
            request_id=f"{suffix}-{task}",
            raw_response={"request_id": f"{suffix}-{task}"},
        )

    return NewsRecord(
        article=article,
        analysis=NewsAnalysis(
            analysis_id=f"analysis-{suffix}",
            news_id=article.news_id,
            company_id=article.company_id,
            emotion=result("emotion"),
            news_category=result("newscat"),
            entity=result("entity"),
            source_locator="test",
        ),
    )


def workflow_for(store):
    companies = CompanyResolver(FakeEFDW())
    news = NewsService(SimpleNamespace(), SimpleNamespace(), store)
    return ResearchOrchestrator(
        companies,
        news,
        EmptyDocuments(),
        SourceCoverageService(store),
    )


def sections(report):
    return {section.section_id: section for section in report.analysis_sections}


def test_six_part_report_separates_positive_risk_industry_and_gaps(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    store.save(make_record("official"))
    report = workflow_for(store).run("300750", "trace-six")
    parts = sections(report)

    assert list(parts) == [
        "financial_performance",
        "positive_factors",
        "risk_factors",
        "industry_environment",
        "event_timeline",
        "research_gaps",
    ]
    assert "不等同于企业经营改善" in parts["positive_factors"].content
    assert "流动比率" in parts["risk_factors"].content
    assert "不推断变化原因" in parts["risk_factors"].content
    assert parts["industry_environment"].status == DataStatus.missing
    assert "不作为近期行业证据" in parts["industry_environment"].content
    assert report.source_coverage.concentration.status == "insufficient"
    assert "数据不足" in report.source_coverage.concentration.reason
    assert "不能据此形成企业整体经营评级" in parts["research_gaps"].content
    assert "https://example.com/official" in parts["event_timeline"].content
    assert any(item.kind == "source_coverage" for item in report.evidence)
    assert validate_report_citations(report) == []
    assert [trace.tool for trace in report.tool_trace][-2:] == [
        "generate_research_report",
        "validate_report_citations",
    ]


def test_negative_news_is_candidate_not_established_risk_fact(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    store.save(make_record(
        "negative-media",
        emotion="消极",
        source_type=SourceType.financial_media,
        source_group="source_group:media",
    ))
    report = workflow_for(store).run("300750", "trace-risk")

    risk = sections(report)["risk_factors"]
    assert "负面文本报道候选" in risk.content
    assert "不直接构成风险事实" in risk.content
    assert validate_report_citations(report) == []


def test_industry_section_accepts_only_industry_sources(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    store.save(make_record(
        "industry",
        source_type=SourceType.industry_source,
        source_group="source_group:industry",
        text="行业协会发布2025年统计数据，口径为年度出货量。",
    ))
    report = workflow_for(store).run("300750", "trace-industry")

    industry = sections(report)["industry_environment"]
    assert industry.status == DataStatus.available
    assert "行业材料" in industry.content
    assert "口径为年度出货量" in industry.content
    assert validate_report_citations(report) == []


def test_confirmed_event_timeline_preserves_all_links_and_multi_source_boundary(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    official = make_record("official", source_group="source_group:company")
    media = make_record(
        "media",
        source_type=SourceType.financial_media,
        source_group="source_group:media",
        days=1,
    )
    store.save(official)
    store.save(media)
    MaterialRelationService(store).confirm_event(
        [official.article.news_id, media.article.news_id],
        "人工核对为同一年度报告事件",
    )

    report = workflow_for(store).run("300750", "trace-timeline")
    parts = sections(report)

    assert "已确认事件，2 个已确认来源组" in parts["event_timeline"].content
    assert "https://example.com/official" in parts["event_timeline"].content
    assert "https://example.com/media" in parts["event_timeline"].content
    assert "多来源组文本判定一致，不代表事实已独立证实" in parts["positive_factors"].content
    assert "多来源组只表示材料来源关系，不表示事实已经独立证实" in parts["research_gaps"].content
    assert report.source_coverage.event_duplicate_rate == 0.5
    assert validate_report_citations(report) == []


def test_empty_materials_return_explicit_gaps_without_nan_or_fake_citations(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    report = workflow_for(store).run("300750", "trace-empty")
    parts = sections(report)

    assert parts["positive_factors"].status == DataStatus.missing
    assert parts["risk_factors"].status == DataStatus.available
    assert "财务风险观察" in parts["risk_factors"].content
    assert "数据不足" in parts["research_gaps"].content
    assert "nan%" not in parts["research_gaps"].content.lower()
    assert validate_report_citations(report) == []


def test_analysis_section_unknown_citation_is_detected(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    store.save(make_record("official"))
    report = workflow_for(store).run("300750", "trace-tamper")
    target = report.analysis_sections[1]
    tampered = target.model_copy(update={"content": target.content + " [coverage:unknown]"})
    report = report.model_copy(update={
        "analysis_sections": [
            tampered if item.section_id == target.section_id else item
            for item in report.analysis_sections
        ],
    })

    issues = validate_report_citations(report)

    assert any(issue.code == "unknown_citation" for issue in issues)


def test_no_risk_observations_still_does_not_claim_no_risk(tmp_path, monkeypatch):
    monkeypatch.setitem(RAW_COMPANY["panel"][1], "current_ratio", 1.7)
    store = SQLiteNewsStore(tmp_path / "db")
    report = workflow_for(store).run("300750", "trace-no-risk")

    risk = sections(report)["risk_factors"]

    assert risk.status == DataStatus.missing
    assert "不代表无风险" in risk.content
    assert validate_report_citations(report) == []

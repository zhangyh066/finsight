import hashlib
from datetime import datetime, timezone

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.schemas import (
    ContentRights,
    ContentScope,
    EvidenceItem,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    ReportSection,
    SourceIndependence,
    SourceType,
    VerificationStatus,
)
from app.services.coverage import SourceCoverageService
from app.services.relations import MaterialRelationService
from app.services.validation import build_evidence_audit


BASE_TIME = datetime(2026, 3, 10, tzinfo=timezone.utc)


def make_record(
    suffix,
    source_type=SourceType.exchange_disclosure,
    content_scope=ContentScope.excerpt,
    content_rights=ContentRights.excerpt_only,
    independence=SourceIndependence.primary,
):
    url = f"https://example.com/{suffix}"
    article = NewsArticle(
        news_id=hashlib.sha256(f"{url}|{suffix}".encode()).hexdigest()[:24],
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title=f"材料-{suffix}",
        text=f"真实材料片段-{suffix}",
        source="测试来源",
        source_type=source_type,
        source_group_id=f"source_group:{suffix}",
        source_independence=independence,
        verification_status=VerificationStatus.original_checked,
        verification_notes="人工核对原始材料与发布渠道",
        source_locator=url,
        published_at=BASE_TIME,
        url=url,
        event_id="event:unchanged",
        content_scope=content_scope,
        content_rights=content_rights,
        document_type="annual_report",
        document_id="300750-2025-annual-report",
    )

    def result(task):
        return FinCUGEResult(
            task=task,
            answer="测试",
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


def test_classification_correction_preserves_content_event_and_model_history(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    original = make_record("official-pdf")
    store.save(original)
    original_hash = store.get(original.article.news_id).article.content_hash
    revisions_before = store.counts()["revisions"]

    corrected = MaterialRelationService(store).correct_classification(
        original.article.news_id,
        source_type=SourceType.company_official,
        document_type="annual_report",
        verification_notes="复核原始 URL 位于宁德时代官网，材料类型为年度报告，来源类型修正为企业官方。",
    )

    assert corrected.article.source_type == SourceType.company_official
    assert corrected.article.document_type == "annual_report"
    assert corrected.article.document_id == original.article.document_id
    assert corrected.article.source_group_id == original.article.source_group_id
    assert corrected.article.event_id == original.article.event_id
    assert corrected.article.text == original.article.text
    assert corrected.article.content_hash == original_hash
    assert corrected.analysis.emotion.request_id == original.analysis.emotion.request_id
    assert store.counts()["revisions"] == revisions_before + 1
    assert "修正为企业官方" in corrected.article.verification_notes


def test_evidence_coverage_metrics_are_separate_and_fact_independence_not_assessed(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    historical = make_record(
        "historical",
        source_type=SourceType.company_official,
        content_scope=ContentScope.full_text,
        content_rights=ContentRights.unknown,
        independence=SourceIndependence.self_disclosure,
    )
    store.save(historical)
    for suffix, independence in [
        ("pdf", SourceIndependence.primary),
        ("media", SourceIndependence.independent_reporting),
        ("industry", SourceIndependence.primary),
    ]:
        store.save(make_record(suffix, independence=independence))

    metrics = SourceCoverageService(store).measure("300750").evidence_coverage

    assert metrics.core_metadata_text_completeness_rate == 1
    assert metrics.original_checked_rate == 1
    assert metrics.text_or_excerpt_coverage_rate == 1
    assert metrics.full_text_scope_rate == 0.25
    assert metrics.excerpt_scope_rate == 0.75
    assert metrics.analysis_rights_coverage == 0.75
    assert metrics.source_group_coverage == 1
    assert metrics.source_independence_known_coverage == 1
    assert metrics.verification_notes_coverage == 1
    assert metrics.live_url_access_rate is None
    assert metrics.live_url_access_status == "not_measured"
    assert metrics.fact_independence_status == "not_assessed"


def test_evidence_audit_distinguishes_ids_references_and_underlying_records():
    evidence = [
        EvidenceItem(
            evidence_id=f"efdw:300750:{year}:roe",
            kind="financial_metric",
            source="EFDW",
            source_locator=f"dws.firm_year_panel/year={year}",
            title="ROE",
            value=0.1,
            period=str(year),
        )
        for year in (2024, 2025)
    ]
    evidence.extend([
        EvidenceItem(
            evidence_id="news:one:article",
            kind="news_article",
            source="source",
            source_locator="https://example.com/one",
            title="材料",
            text="原文",
            url="https://example.com/one",
        ),
        EvidenceItem(
            evidence_id="fincuge:one:emotion",
            kind="news_analysis",
            source="FinCUGE",
            source_locator="/api/emotion#request_id=one",
            title="情绪",
            value="积极",
        ),
        EvidenceItem(
            evidence_id="document:mineru:10:1",
            kind="research_reference",
            source="MinerU",
            source_locator="data/rag_index/chunks.jsonl#chunk_id=10",
            title="学术文献",
            text="片段",
            value={"chunk_id": 10},
        ),
        EvidenceItem(
            evidence_id="coverage:cn_share:300750",
            kind="source_coverage",
            source="SourceCoverage",
            source_locator="SQLite materials/events",
            title="覆盖统计",
            value={},
        ),
    ])
    primary = ReportSection(
        section_id="primary",
        title="正式",
        content="[efdw:300750:2025:roe] [news:one:article] [coverage:cn_share:300750] [efdw:300750:2025:roe]",
        status="available",
        evidence_ids=[],
    )
    legacy = ReportSection(
        section_id="legacy",
        title="兼容",
        content="[efdw:300750:2024:roe] [news:one:article]",
        status="available",
        evidence_ids=[],
    )

    audit = build_evidence_audit(evidence, [primary], [legacy])

    assert audit.total_evidence_count == 6
    assert audit.unique_evidence_id_count == 6
    assert audit.duplicate_evidence_id_count == 0
    assert audit.original_evidence_item_count == 4
    assert audit.underlying_source_record_or_chunk_count == 4
    assert audit.primary_citation_occurrences == 4
    assert audit.primary_unique_cited_id_count == 3
    assert audit.legacy_citation_occurrences == 2
    assert audit.combined_citation_occurrences == 6
    assert audit.combined_unique_cited_id_count == 4
    assert audit.repeated_citation_count == 2
    assert audit.uncited_evidence_count == 2
    assert audit.fact_independence_status == "not_assessed"

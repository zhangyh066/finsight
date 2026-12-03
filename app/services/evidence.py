from app.schemas import (
    CompanyProfile,
    DataStatus,
    EvidenceItem,
    FinancialMetrics,
    NewsRecord,
    RetrievedDocument,
)
from app.services.financial_metadata import METRIC_LABELS


def company_evidence(profile: CompanyProfile) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=f"efdw:{profile.stock_code}:profile",
        kind="company_profile",
        company_id=profile.company_id,
        source=profile.source,
        source_locator=profile.source_locator,
        retrieved_at=profile.retrieved_at,
        title=f"{profile.company_name}企业基本信息",
        value={
            "stock_code": profile.stock_code,
            "company_name": profile.company_name,
            "industry_code": profile.industry_code,
            "industry_category": profile.industry_category,
            "list_date": profile.list_date,
        },
    )


def financial_evidence(panel: list[FinancialMetrics]) -> list[EvidenceItem]:
    evidence = []
    for row in panel:
        for metric, value in row.values.items():
            is_missing = value is None
            evidence.append(EvidenceItem(
                evidence_id=f"efdw:{row.stock_code}:{row.year}:{metric}",
                kind="financial_metric",
                company_id=row.company_id,
                source=row.source,
                source_locator=row.source_locator,
                status=DataStatus.missing if is_missing else DataStatus.available,
                retrieved_at=row.retrieved_at,
                title=f"{row.year} 年{METRIC_LABELS.get(metric, metric)}",
                value=value,
                unit=row.units[metric],
                period=str(row.year),
                limitations=["EFDW 原始值为 NULL，不按 0 处理。"] if is_missing else [],
            ))
    return evidence


def news_evidence(record: NewsRecord) -> list[EvidenceItem]:
    article = record.article
    analysis = record.analysis
    items = [EvidenceItem(
        evidence_id=f"news:{article.news_id}:article",
        kind="news_article",
        company_id=article.company_id,
        source=article.source,
        source_locator=article.source_locator,
        retrieved_at=article.retrieved_at,
        title=article.title,
        text=article.text,
        url=article.url,
        published_at=article.published_at,
        published_at_precision=article.published_at_precision,
        value={
            "news_id": article.news_id,
            "source_type": article.source_type.value,
            "source_group_id": article.source_group_id,
            "source_independence": article.source_independence.value,
            "content_rights": article.content_rights.value,
            "content_scope": article.content_scope.value,
            "verification_status": article.verification_status.value,
            "publisher": article.publisher,
            "document_type": article.document_type,
            "document_id": article.document_id,
            "reporting_period": article.reporting_period,
            "event_id": article.event_id,
            "event_type": article.event_type,
        },
    )]
    results = {
        "emotion": analysis.emotion,
        "newscat": analysis.news_category,
        "entity": analysis.entity,
    }
    for task, result in results.items():
        items.append(EvidenceItem(
            evidence_id=f"fincuge:{article.news_id}:{task}",
            kind="news_analysis",
            company_id=article.company_id,
            source=analysis.source,
            source_locator=f"/api/{task}#request_id={result.request_id}",
            retrieved_at=analysis.retrieved_at,
            title=f"{article.title} — FinCUGE {task}",
            value=result.answer,
            confidence=result.confidence,
            limitations=[
                analysis.interpretation_boundary,
                f"decision={result.decision}; reason={result.decision_reason}",
                *result.flags,
            ],
        ))
    return items


def document_evidence(document: RetrievedDocument) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=f"document:{document.document_id}",
        kind="research_reference",
        company_id=document.company_id,
        source=document.source,
        source_locator=document.source_locator,
        retrieved_at=document.retrieved_at,
        title=document.doc_name,
        text=document.excerpt,
        value={
            "heading": document.heading,
            "index": document.index,
            "chunk_id": document.chunk_id,
            "retrieval_score": document.retrieval_score,
            "recall_sources": document.recall_sources,
        },
        limitations=["研究知识参考：现有语料为学术文献，不作为企业公告或企业事件证据。"],
    )

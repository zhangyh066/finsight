from app.finsight.models import AnalysisResult, CompanyNewsItem, CompanyWatchItem
from app.schemas import EvidenceItem


def article_evidence(company: CompanyWatchItem, item: CompanyNewsItem) -> EvidenceItem:
    record = item.news
    return EvidenceItem(
        evidence_id=f"{record.news_id}:article",
        kind="news_article",
        company_id=company.company_id,
        source=record.publisher,
        source_locator=record.canonical_url,
        retrieved_at=record.collected_at,
        title=record.title,
        text=f"{record.title}\n{record.content}",
        url=record.original_url,
        published_at=record.published_at,
        published_at_precision=(
            record.published_at_precision if record.published_at_precision != "missing" else None
        ),
        value={
            "news_id": record.news_id,
            "source_type": record.source_type,
            "source_group_id": None,
            "source_independence": "unknown",
            "content_rights": record.content_rights,
            "content_scope": record.content_scope,
            "verification_status": "unverified",
            "publisher": record.publisher,
            "document_type": record.document_type,
            "document_id": record.document_id,
            "document_url": str(record.document_url) if record.document_url else None,
            "reporting_period": record.reporting_period,
            "event_id": None,
            "match_type": item.match_type,
            "matched_alias": item.matched_alias,
        },
        limitations=[
            *record.limitations,
            "该材料证明来源发布了对应内容，不证明其中陈述已经独立核实。",
        ],
    )


def analysis_evidence(company: CompanyWatchItem, item: CompanyNewsItem, result: AnalysisResult) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=f"fincuge:{item.news_id}:{result.task}",
        kind="news_analysis",
        company_id=company.company_id,
        source="FinCUGE",
        source_locator=f"/api/{result.task}#request_id={result.request_id}",
        retrieved_at=result.retrieved_at,
        title=f"{item.news.title} — FinCUGE {'标题情绪' if result.input_scope == 'title' else result.task}",
        value=result.answer,
        confidence=result.confidence,
        limitations=[
            f"decision={result.decision}; reason={result.decision_reason}",
            f"模型输入：{'新闻标题' if result.input_scope == 'title' else '新闻正文'}",
            *result.flags,
        ],
    )

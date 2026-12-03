import re
from collections import Counter

from app.schemas import AdapterIssue, DataStatus, EvidenceAudit, EvidenceItem, ResearchReport


CITATION_PATTERN = re.compile(r"\[((?:efdw|news|fincuge|document|coverage):[^\]]+)\]")


def validate_evidence(items: list[EvidenceItem]) -> tuple[list[EvidenceItem], list[AdapterIssue]]:
    valid = []
    issues = []
    seen = set()
    for item in items:
        problem = None
        if item.evidence_id in seen:
            problem = "证据 ID 重复"
        elif item.kind == "financial_metric" and item.source != "EFDW":
            problem = "财务指标来源不是 EFDW"
        elif item.kind == "news_article" and not all([
            item.source,
            item.text,
            item.url,
            item.published_at,
        ]):
            problem = "新闻缺少正文、来源、时间或原始链接"
        elif item.kind in {"research_reference", "company_document"} and not all([
            item.source,
            item.title,
            item.text,
            item.source_locator,
        ]):
            problem = "文献缺少文献名、片段或索引位置"
        if problem:
            issues.append(AdapterIssue(
                source=item.source,
                code="evidence_validation_failed",
                message=f"{item.evidence_id}: {problem}，已从报告中排除",
            ))
            continue
        seen.add(item.evidence_id)
        valid.append(item)
    return valid, issues


def validate_report_citations(report: ResearchReport) -> list[AdapterIssue]:
    evidence_by_id = {item.evidence_id: item for item in report.evidence}
    issues = []
    for section in [*report.sections, *report.analysis_sections]:
        cited = set(CITATION_PATTERN.findall(section.content))
        declared = set(section.evidence_ids)
        unknown = sorted((cited | declared) - set(evidence_by_id))
        undeclared = sorted(cited - declared)
        not_cited = sorted(declared - cited)
        for evidence_id in unknown:
            issues.append(AdapterIssue(
                source="EvidenceValidator",
                code="unknown_citation",
                message=f"{section.section_id} 引用了不存在的证据 {evidence_id}",
            ))
        for evidence_id in undeclared + not_cited:
            issues.append(AdapterIssue(
                source="EvidenceValidator",
                code="citation_mismatch",
                message=f"{section.section_id} 的引用声明不一致：{evidence_id}",
            ))
    return issues


def build_evidence_audit(
    evidence: list[EvidenceItem],
    analysis_sections: list,
    legacy_sections: list,
) -> EvidenceAudit:
    ids = [item.evidence_id for item in evidence]
    counts = Counter(ids)

    def citations(sections) -> list[str]:
        return [
            evidence_id
            for section in sections
            for evidence_id in CITATION_PATTERN.findall(section.content)
        ]

    primary = citations(analysis_sections)
    legacy = citations(legacy_sections)
    combined = [*primary, *legacy]
    original = [item for item in evidence if item.kind not in {"news_analysis", "source_coverage"}]
    underlying = (
        len({item.source_locator for item in evidence if item.kind == "financial_metric"})
        + len({item.source_locator for item in evidence if item.kind == "company_profile"})
        + len({str(item.url) for item in evidence if item.kind == "news_article"})
        + len({
            item.value.get("chunk_id")
            for item in evidence
            if item.kind == "research_reference" and isinstance(item.value, dict)
        })
    )
    return EvidenceAudit(
        total_evidence_count=len(evidence),
        unique_evidence_id_count=len(counts),
        duplicate_evidence_id_count=sum(count > 1 for count in counts.values()),
        original_evidence_item_count=len(original),
        underlying_source_record_or_chunk_count=underlying,
        primary_citation_occurrences=len(primary),
        primary_unique_cited_id_count=len(set(primary)),
        primary_repeat_citation_count=len(primary) - len(set(primary)),
        legacy_citation_occurrences=len(legacy),
        legacy_unique_cited_id_count=len(set(legacy)),
        legacy_repeat_citation_count=len(legacy) - len(set(legacy)),
        combined_citation_occurrences=len(combined),
        combined_unique_cited_id_count=len(set(combined)),
        repeated_citation_count=len(combined) - len(set(combined)),
        uncited_evidence_count=len(set(ids) - set(combined)),
        by_kind=dict(Counter(item.kind for item in evidence)),
        fact_independence_status="not_assessed",
    )


def report_status(report: ResearchReport) -> DataStatus:
    if not report.evidence:
        return DataStatus.error
    if report.errors or any(
        section.status in {DataStatus.missing, DataStatus.partial, DataStatus.error}
        for section in [*report.sections, *report.analysis_sections]
    ):
        return DataStatus.partial
    return DataStatus.available

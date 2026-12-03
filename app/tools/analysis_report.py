from collections import defaultdict

from app.schemas import (
    DataStatus,
    EvidenceItem,
    NewsRecord,
    ReportSection,
    SourceCoverage,
    SourceType,
)
from app.services.financial_metadata import METRIC_LABELS


RISK_DIRECTIONS = {
    "revenue": "down",
    "net_income": "down",
    "roe": "down",
    "roa": "down",
    "gross_margin": "down",
    "current_ratio": "down",
    "ocf": "down",
    "leverage": "up",
}


def cite(*evidence_ids: str) -> str:
    return " " + " ".join(f"[{evidence_id}]" for evidence_id in evidence_ids)


def unique(values):
    return list(dict.fromkeys(values))


def published_text(record: NewsRecord) -> str:
    article = record.article
    if article.published_at_precision == "date":
        return article.published_at.date().isoformat()
    return article.published_at.isoformat()


def source_state(record: NewsRecord, records: list[NewsRecord]) -> str:
    article = record.article
    if not article.event_id:
        return "single_source" if article.source_group_id else "unknown_independence"
    members = [item for item in records if item.article.event_id == article.event_id]
    groups = {item.article.source_group_id for item in members if item.article.source_group_id}
    if len(groups) >= 2:
        sentiments = {item.analysis.emotion.answer for item in members}
        return "multi_source_consistent" if len(sentiments) == 1 else "multi_source_mixed"
    if len(groups) == 1:
        return "single_source"
    return "unknown_independence"


def source_state_text(status: str) -> str:
    return {
        "single_source": "单一来源组",
        "multi_source_consistent": "多来源组文本判定一致，不代表事实已独立证实",
        "multi_source_mixed": "多来源组文本判定存在差异，不代表事实已独立证实",
        "unknown_independence": "来源组未确认",
    }[status]


def build_analysis_sections(
    financial_section: ReportSection,
    changes_section: ReportSection,
    news: list[NewsRecord],
    evidence: list[EvidenceItem],
    coverage: SourceCoverage | None,
) -> list[ReportSection]:
    evidence_ids = {item.evidence_id for item in evidence}
    sections = [ReportSection(
        section_id="financial_performance",
        title="01 · 财务表现",
        content=financial_section.content + "\n\n**历史变化**\n\n" + changes_section.content,
        status=(
            DataStatus.available
            if financial_section.status == DataStatus.available and changes_section.status == DataStatus.available
            else DataStatus.partial
        ),
        evidence_ids=unique([*financial_section.evidence_ids, *changes_section.evidence_ids]),
    )]

    positive_lines = []
    positive_ids = []
    for record in news:
        if record.analysis.emotion.answer != "积极":
            continue
        article_id = f"news:{record.article.news_id}:article"
        analysis_id = f"fincuge:{record.article.news_id}:emotion"
        if article_id not in evidence_ids or analysis_id not in evidence_ids:
            continue
        article = record.article
        rights_note = "；历史正文权限未确认，仅保留来源与历史模型结果" if article.content_rights.value == "unknown" else ""
        positive_lines.append(
            f"- **{article.title}**（{article.source_type.value}/{article.source_name}，{published_text(record)}，"
            f"[原文]({article.original_url})）。FinCUGE 文本情绪为积极（{record.analysis.emotion.decision}）；"
            f"{source_state_text(source_state(record, news))}{rights_note}。"
            "这只是来源中的积极表述，不等同于企业经营改善。"
            f"{cite(article_id, analysis_id)}"
        )
        positive_ids.extend([article_id, analysis_id])
    sections.append(ReportSection(
        section_id="positive_factors",
        title="02 · 积极因素（来源表述）",
        content="\n".join(positive_lines) if positive_lines else "现有材料未提供积极因素候选；这不代表企业没有积极因素。",
        status=DataStatus.available if positive_lines else DataStatus.missing,
        evidence_ids=positive_ids,
    ))

    risk_lines, risk_ids = financial_risk_observations(evidence)
    for record in news:
        article = record.article
        is_negative = record.analysis.emotion.answer == "消极"
        has_risk_event = bool(article.event_type and article.event_type != "无")
        if not is_negative and not has_risk_event:
            continue
        article_id = f"news:{article.news_id}:article"
        analysis_id = f"fincuge:{article.news_id}:{'emotion' if is_negative else 'entity'}"
        if article_id not in evidence_ids or analysis_id not in evidence_ids:
            continue
        label = "负面文本报道候选" if is_negative else f"风险事件类型：{article.event_type}"
        risk_lines.append(
            f"- **{article.title}**（{article.source_type.value}/{article.source_name}，{published_text(record)}，"
            f"[原文]({article.original_url})）。{label}；{source_state_text(source_state(record, news))}。"
            "该条目需要结合原始材料核查，不直接构成风险事实或股价判断。"
            f"{cite(article_id, analysis_id)}"
        )
        risk_ids.extend([article_id, analysis_id])
    sections.append(ReportSection(
        section_id="risk_factors",
        title="03 · 风险与负面信息",
        content="\n".join(risk_lines) if risk_lines else "未录入风险信息，不代表无风险；财务与外部风险覆盖仍可能存在缺口。",
        status=DataStatus.available if risk_lines else DataStatus.missing,
        evidence_ids=risk_ids,
    ))

    industry_lines = []
    industry_ids = []
    for record in news:
        article = record.article
        if article.source_type != SourceType.industry_source:
            continue
        article_id = f"news:{article.news_id}:article"
        if article_id not in evidence_ids:
            continue
        excerpt = ""
        if article.content_rights.value in {"full_text", "excerpt_only"} and article.content_scope.value != "metadata_only":
            excerpt = " 片段：" + article.text[:240].replace("\n", " ")
        industry_lines.append(
            f"- **{article.title}**（{article.source_name}，{published_text(record)}，"
            f"[原文]({article.original_url})）。行业材料，统计口径与报告期需按原文核查。{excerpt}{cite(article_id)}"
        )
        industry_ids.append(article_id)
    sections.append(ReportSection(
        section_id="industry_environment",
        title="04 · 行业与竞争环境",
        content=(
            "\n".join(industry_lines) if industry_lines else
            "未接入行业与竞争材料，不能判断行业供需、产品价格、竞争对手或政策变化。"
            "MinerU 学术文献仅作研究方法参考，不作为近期行业证据。"
        ),
        status=DataStatus.available if industry_lines else DataStatus.missing,
        evidence_ids=industry_ids,
    ))

    groups = defaultdict(list)
    for record in news:
        key = record.article.event_id or f"material:{record.article.news_id}"
        groups[key].append(record)
    ordered_groups = sorted(
        groups.items(),
        key=lambda item: min(record.article.published_at for record in item[1]),
        reverse=True,
    )
    timeline_lines = []
    timeline_ids = []
    for event_key, records in ordered_groups[:20]:
        records = sorted(records, key=lambda item: item.article.published_at)
        article_ids = [f"news:{record.article.news_id}:article" for record in records]
        if not all(article_id in evidence_ids for article_id in article_ids):
            continue
        first = records[0]
        sources = "；".join(
            f"{record.article.source_type.value}/{record.article.source_name}（{published_text(record)}，"
            f"[原文]({record.article.original_url})）"
            for record in records
        )
        groups_count = len({record.article.source_group_id for record in records if record.article.source_group_id})
        relation = (
            f"已确认事件，{groups_count} 个已确认来源组" if first.article.event_id
            else "事件归属未确认，按单篇材料独立展示"
        )
        last_updated = max(record.saved_at for record in records).isoformat()
        timeline_lines.append(
            f"- **{first.article.title}**：首次发布时间 {first.article.published_at.isoformat()}；"
            f"最近平台更新时间 {last_updated}；{relation}。{sources}。"
            "事件关联不等于事实独立验证。"
            f"{cite(*article_ids)}"
        )
        timeline_ids.extend(article_ids)
    sections.append(ReportSection(
        section_id="event_timeline",
        title="05 · 关键事件时间线",
        content="\n".join(timeline_lines) if timeline_lines else "没有可展示的关键事件。候选事件不会进入正式时间线。",
        status=DataStatus.available if timeline_lines else DataStatus.missing,
        evidence_ids=timeline_ids,
    ))

    gap_lines, gap_ids, gap_status = research_gaps(news, evidence_ids, coverage)
    sections.append(ReportSection(
        section_id="research_gaps",
        title="06 · 信息缺口与研究结论",
        content="\n".join(gap_lines),
        status=gap_status,
        evidence_ids=gap_ids,
    ))
    return sections


def financial_risk_observations(evidence: list[EvidenceItem]) -> tuple[list[str], list[str]]:
    by_metric = defaultdict(dict)
    for item in evidence:
        if item.kind == "financial_metric" and item.period:
            by_metric[item.evidence_id.rsplit(":", 1)[-1]][int(item.period)] = item
    years = sorted({year for values in by_metric.values() for year in values})
    if len(years) < 2:
        return [], []
    previous_year, latest_year = years[-2], years[-1]
    lines = []
    ids = []
    for metric, direction in RISK_DIRECTIONS.items():
        previous = by_metric.get(metric, {}).get(previous_year)
        latest = by_metric.get(metric, {}).get(latest_year)
        if not previous or not latest:
            continue
        if not isinstance(previous.value, (int, float)) or not isinstance(latest.value, (int, float)):
            continue
        delta = latest.value - previous.value
        triggered = delta < 0 if direction == "down" else delta > 0
        if not triggered:
            continue
        label = METRIC_LABELS.get(metric, metric)
        lines.append(
            f"- 财务风险观察：{label}由 {previous_year} 年的 {previous.value:.12g} "
            f"变为 {latest_year} 年的 {latest.value:.12g}（差额 {delta:.12g} {latest.unit or ''}）。"
            "这里只提示指标变化，不推断变化原因、风险等级或投资建议。"
            f"{cite(previous.evidence_id, latest.evidence_id)}"
        )
        ids.extend([previous.evidence_id, latest.evidence_id])
    return lines, ids


def research_gaps(
    news: list[NewsRecord],
    evidence_ids: set[str],
    coverage: SourceCoverage | None,
) -> tuple[list[str], list[str], DataStatus]:
    if coverage is None:
        return ["来源覆盖统计不可用，无法形成来源代表性判断。"], [], DataStatus.missing
    coverage_id = f"coverage:{coverage.company_id}"
    ids = [coverage_id] if coverage_id in evidence_ids else []
    citation = cite(coverage_id) if ids else ""
    missing_types = [item.source_type.value for item in coverage.source_types if item.material_count == 0]
    duplicate_text = (
        "数据不足" if coverage.event_duplicate_rate is None else f"{coverage.event_duplicate_rate:.1%}"
    )
    completeness_text = (
        "数据不足" if coverage.evidence_completeness_rate is None else f"{coverage.evidence_completeness_rate:.1%}"
    )
    lines = [
        f"- 有效材料 {coverage.valid_material_count} 条，不同事件 {coverage.distinct_event_count} 个，"
        f"已确认独立来源组 {coverage.concentration.independent_source_group_count} 个；"
        f"事件重复率 {duplicate_text}。{citation}",
        f"- 单一来源组事件 {coverage.concentration.single_source_event_count} 个，"
        f"多来源组事件 {coverage.concentration.multi_source_event_count} 个，"
        f"来源独立性未知事件 {coverage.concentration.unknown_independence_event_count} 个。"
        "多来源组只表示材料来源关系，不表示事实已经独立证实。"
        f"{citation}",
        f"- 来源类型缺口：{', '.join(missing_types) if missing_types else '无'}。"
        "未接入某种来源不等于该类信息不存在。"
        f"{citation}",
        f"- 核心元数据与文本完整率 {completeness_text}；"
        f"无效材料 {coverage.invalid_material_count} 条，候选事件 {coverage.candidate_event_count} 个，"
        f"待核查事件 {coverage.needs_review_event_count} 个。核心字段完整不代表来源具有代表性。{citation}",
        f"- 集中度诊断：{coverage.concentration.reason}{citation}",
        "- 当前只能形成上述证据覆盖结论，不能据此形成企业整体经营评级、股价预测或投资评级。",
    ]
    status = DataStatus.partial if coverage.sample_status == "insufficient" or missing_types else DataStatus.available
    return lines, ids, status

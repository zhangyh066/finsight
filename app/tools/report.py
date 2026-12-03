from collections import defaultdict
from uuid import uuid4

from app.schemas import (
    DataStatus,
    EvidenceItem,
    FinancialMetrics,
    NewsRecord,
    ReportSection,
    ResearchReport,
    RetrievedDocument,
    SourceCoverage,
)
from app.services.company_resolver import CompanyFinancialData
from app.services.financial_metadata import METRIC_LABELS
from app.services.validation import build_evidence_audit, report_status
from app.tools.analysis_report import build_analysis_sections


CORE_METRICS = ["revenue", "net_income", "roe", "roa", "leverage", "current_ratio"]
CHANGE_METRICS = ["revenue", "net_income", "roe"]


def cite(*evidence_ids: str) -> str:
    return " " + " ".join(f"[{evidence_id}]" for evidence_id in evidence_ids)


def format_value(item: EvidenceItem) -> str:
    if item.value is None:
        return "缺失（EFDW NULL，不按 0 处理）"
    if isinstance(item.value, float):
        if item.unit == "元":
            return f"{item.value:,.2f} 元"
        return f"{item.value:.12g}" + (f" {item.unit}" if item.unit else "")
    if isinstance(item.value, int) and item.unit == "元":
        return f"{item.value:,} 元"
    return f"{item.value}" + (f" {item.unit}" if item.unit else "")


def build_report(
    trace_id: str,
    company_data: CompanyFinancialData,
    panel: list[FinancialMetrics],
    news: list[NewsRecord],
    documents: list[RetrievedDocument],
    evidence: list[EvidenceItem],
    tool_trace: list,
    errors: list,
    limitations: list[str],
    source_coverage: SourceCoverage | None = None,
) -> ResearchReport:
    profile = company_data.profile
    by_id = {item.evidence_id: item for item in evidence}
    sections = []

    profile_id = f"efdw:{profile.stock_code}:profile"
    years = sorted({int(item.period) for item in evidence if item.kind == "financial_metric" and item.period})
    coverage_text = (
        f"EFDW 财务覆盖 {min(years)}–{max(years)} 年；已录入新闻 {len(news)} 篇；"
        f"本次检索研究文献 {len(documents)} 条。新闻与文献分别保留各自时间和覆盖范围。"
        if years else
        f"EFDW 未返回财务面板；已录入新闻 {len(news)} 篇；研究文献 {len(documents)} 条。"
    )
    sections.append(ReportSection(
        section_id="coverage",
        title="数据覆盖范围",
        content=coverage_text + cite(profile_id),
        status=DataStatus.partial if not years else DataStatus.available,
        evidence_ids=[profile_id],
    ))

    company_text = (
        f"{profile.company_name}（{profile.stock_code}），统一企业 ID：`{profile.company_id}`。"
        f"行业：{profile.industry_category or '缺失'}；行业代码：{profile.industry_code or '缺失'}；"
        f"上市日期：{profile.list_date or '缺失'}。"
    )
    sections.append(ReportSection(
        section_id="company",
        title="企业基本信息",
        content=company_text + cite(profile_id),
        status=DataStatus.available,
        evidence_ids=[profile_id],
    ))

    financial_by_metric = defaultdict(dict)
    for item in evidence:
        if item.kind == "financial_metric" and item.period:
            metric = item.evidence_id.rsplit(":", 1)[-1]
            financial_by_metric[metric][int(item.period)] = item
    latest_year = max(years) if years else None
    financial_lines = []
    financial_ids = []
    if latest_year is not None:
        for metric in CORE_METRICS:
            item = financial_by_metric.get(metric, {}).get(latest_year)
            if item is None:
                financial_lines.append(f"- {METRIC_LABELS.get(metric, metric)}：EFDW 未返回该字段，证据不足。")
                continue
            financial_lines.append(f"- {METRIC_LABELS.get(metric, metric)}：{format_value(item)}。{cite(item.evidence_id)}")
            financial_ids.append(item.evidence_id)
    else:
        financial_lines.append("EFDW 财务面板缺失，不生成财务数值。")
    sections.append(ReportSection(
        section_id="financial",
        title=f"财务画像（{latest_year} 年）" if latest_year else "财务画像",
        content="\n".join(financial_lines),
        status=DataStatus.available if latest_year else DataStatus.missing,
        evidence_ids=financial_ids,
    ))

    change_lines = []
    change_ids = []
    if len(years) >= 2:
        previous_year = years[-2]
        for metric in CHANGE_METRICS:
            latest = financial_by_metric.get(metric, {}).get(latest_year)
            previous = financial_by_metric.get(metric, {}).get(previous_year)
            if not latest or not previous or latest.value is None or previous.value is None:
                change_lines.append(f"- {METRIC_LABELS.get(metric, metric)}：相邻年度证据不足，不计算变化。")
                continue
            delta = latest.value - previous.value
            unit = latest.unit or ""
            delta_text = f"{delta:,.2f}" if unit == "元" else f"{delta:.12g}"
            change_lines.append(
                f"- {METRIC_LABELS.get(metric, metric)}：{previous_year} 年为 {format_value(previous)}，"
                f"{latest_year} 年为 {format_value(latest)}；差额 {delta_text} {unit}。"
                f"{cite(previous.evidence_id, latest.evidence_id)}"
            )
            change_ids.extend([previous.evidence_id, latest.evidence_id])
    else:
        change_lines.append("相邻年度数据不足，不生成变化判断。")
    sections.append(ReportSection(
        section_id="changes",
        title="值得关注的变化（仅相邻年度比较）",
        content="\n".join(change_lines),
        status=DataStatus.available if change_ids else DataStatus.missing,
        evidence_ids=change_ids,
    ))

    news_lines = []
    news_ids = []
    valid_news = [record for record in news if f"news:{record.article.news_id}:article" in by_id]
    for record in valid_news:
        article = record.article
        analysis = record.analysis
        ids = [
            f"news:{article.news_id}:article",
            f"fincuge:{article.news_id}:emotion",
            f"fincuge:{article.news_id}:newscat",
            f"fincuge:{article.news_id}:entity",
        ]
        if not all(evidence_id in by_id for evidence_id in ids):
            continue
        news_lines.append(
            f"- **{article.title}**（{article.source}，"
            f"{article.published_at.date().isoformat() if article.published_at_precision == 'date' else article.published_at.isoformat()}，"
            f"[原文]({article.url})）。FinCUGE：情绪={analysis.emotion.answer}"
            f"（{analysis.emotion.decision}），分类={analysis.news_category.answer}"
            f"（{analysis.news_category.decision}），主体={analysis.entity.answer}"
            f"（{analysis.entity.decision}）。以上仅为文本分析，不是股价预测。{cite(*ids)}"
        )
        news_ids.extend(ids)
    if not news_lines:
        news_lines.append("未录入有来源且通过校验的企业新闻，不生成新闻事件、热点或情绪结论。")
    sections.append(ReportSection(
        section_id="news",
        title="已录入新闻与 FinCUGE 文本分析",
        content="\n".join(news_lines),
        status=DataStatus.available if news_ids else DataStatus.missing,
        evidence_ids=news_ids,
    ))

    document_lines = []
    document_ids = []
    for document in documents:
        evidence_id = f"document:{document.document_id}"
        if evidence_id not in by_id:
            continue
        document_lines.append(
            f"- 《{document.doc_name}》{document.heading or '未标注章节'}：{document.excerpt}"
            f"（检索分 {document.retrieval_score:.6f}；{document.recall_sources}）。{cite(evidence_id)}"
        )
        document_ids.append(evidence_id)
    if not document_lines:
        document_lines.append("现有索引未返回可用文献片段，不伪造文献引用。")
    else:
        document_lines.insert(0, "以下仅为金融学术研究知识参考，不作为该公司公告或经营事件证据：")
    sections.append(ReportSection(
        section_id="documents",
        title="研究知识参考（非企业公告）",
        content="\n".join(document_lines),
        status=DataStatus.available if document_ids else DataStatus.missing,
        evidence_ids=document_ids,
    ))

    all_limitations = list(dict.fromkeys([
        *limitations,
        "MinerU 当前语料为金融学术文献，不是宁德时代公告或完整企业研报库。",
        "FinCUGE 情绪、分类和主体抽取仅描述输入文本，不构成股票涨跌预测或投资建议。",
        "本报告由 evidence_template 确定性模板生成，未调用外部 LLM。",
    ]))
    limitation_text = "\n".join(f"- {item}" for item in all_limitations)
    if errors:
        limitation_text += "\n" + "\n".join(
            f"- {error.source}/{error.code}：{error.message}" for error in errors
        )
    sections.append(ReportSection(
        section_id="limitations",
        title="数据缺口与使用边界",
        content=limitation_text,
        status=DataStatus.partial if all_limitations or errors else DataStatus.available,
        evidence_ids=[],
    ))

    section_by_id = {section.section_id: section for section in sections}
    analysis_sections = build_analysis_sections(
        financial_section=section_by_id["financial"],
        changes_section=section_by_id["changes"],
        news=news,
        evidence=evidence,
        coverage=source_coverage,
    )

    evidence_audit = build_evidence_audit(evidence, analysis_sections, sections)

    report = ResearchReport(
        report_id=uuid4().hex,
        trace_id=trace_id,
        company=profile,
        status=DataStatus.partial,
        sections=sections,
        analysis_sections=analysis_sections,
        source_coverage=source_coverage,
        evidence_audit=evidence_audit,
        evidence=evidence,
        tool_trace=tool_trace,
        errors=errors,
        limitations=all_limitations,
    )
    return report.model_copy(update={"status": report_status(report)})

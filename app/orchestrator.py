import os
import time
from operator import add
from typing import Annotated, Any, TypedDict

os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"

from langgraph.graph import END, START, StateGraph

from app.adapters.errors import AdapterError
from app.schemas import (
    AdapterIssue,
    CompanyProfile,
    DataStatus,
    EvidenceItem,
    FinancialMetrics,
    NewsRecord,
    ResearchReport,
    RetrievedDocument,
    SourceCoverage,
    ToolTrace,
)
from app.services.company_resolver import CompanyFinancialData, CompanyResolver
from app.services.coverage import SourceCoverageService
from app.services.documents import DocumentService
from app.services.evidence import (
    company_evidence,
    document_evidence,
    financial_evidence,
    news_evidence,
)
from app.services.news import NewsService
from app.services.validation import report_status, validate_evidence, validate_report_citations
from app.tools.report import build_report


DEFAULT_DOCUMENT_QUERY = "企业财务分析 盈利能力 偿债能力 ROA ROE 研究方法"


class ResearchState(TypedDict, total=False):
    query: str
    trace_id: str
    document_query: str
    top_k: int
    company_data: CompanyFinancialData
    profile: CompanyProfile
    panel: list[FinancialMetrics]
    news: list[NewsRecord]
    documents: list[RetrievedDocument]
    source_coverage: SourceCoverage
    evidence: Annotated[list[EvidenceItem], add]
    validated_evidence: list[EvidenceItem]
    errors: Annotated[list[AdapterIssue], add]
    limitations: Annotated[list[str], add]
    tool_trace: Annotated[list[ToolTrace], add]
    report: ResearchReport


def issue(exc: AdapterError) -> AdapterIssue:
    return AdapterIssue(source=exc.source, code=exc.code, message=exc.message)


def elapsed(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


class ResearchOrchestrator:
    def __init__(
        self,
        companies: CompanyResolver,
        news: NewsService,
        documents: DocumentService,
        coverage: SourceCoverageService | None = None,
    ):
        self.companies = companies
        self.news = news
        self.documents = documents
        self.coverage = coverage
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(ResearchState)
        graph.add_node("resolve_company", self._resolve_company)
        graph.add_node("get_financial_metrics", self._get_financial_metrics)
        graph.add_node("search_company_news", self._search_company_news)
        graph.add_node("analyze_financial_news", self._analyze_financial_news)
        graph.add_node("retrieve_research_documents", self._retrieve_documents)
        graph.add_node("validate_evidence", self._validate_evidence)
        graph.add_node("generate_research_report", self._generate_report)
        graph.add_node("validate_report_citations", self._validate_citations)
        graph.add_edge(START, "resolve_company")
        graph.add_edge("resolve_company", "get_financial_metrics")
        graph.add_edge("get_financial_metrics", "search_company_news")
        graph.add_edge("search_company_news", "analyze_financial_news")
        graph.add_edge("analyze_financial_news", "retrieve_research_documents")
        graph.add_edge("retrieve_research_documents", "validate_evidence")
        graph.add_edge("validate_evidence", "generate_research_report")
        graph.add_edge("generate_research_report", "validate_report_citations")
        graph.add_edge("validate_report_citations", END)
        return graph.compile()

    def _resolve_company(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            result = self.companies.resolve(state["query"])
        except AdapterError as exc:
            return {
                "errors": [issue(exc)],
                "tool_trace": [ToolTrace(
                    tool="resolve_company",
                    status=DataStatus.error,
                    latency_ms=elapsed(started),
                    detail=exc.code,
                )],
            }
        if result is None:
            return {
                "errors": [AdapterIssue(
                    source="EFDW",
                    code="company_not_resolved",
                    message="EFDW 未返回可确认的企业",
                )],
                "tool_trace": [ToolTrace(
                    tool="resolve_company",
                    status=DataStatus.missing,
                    latency_ms=elapsed(started),
                )],
            }
        return {
            "company_data": result,
            "profile": result.profile,
            "evidence": [company_evidence(result.profile)],
            "tool_trace": [ToolTrace(
                tool="resolve_company",
                status=DataStatus.available,
                latency_ms=elapsed(started),
                detail=result.profile.company_id,
            )],
        }

    def _get_financial_metrics(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        company_data = state.get("company_data")
        if company_data is None:
            return {"tool_trace": [ToolTrace(
                tool="get_financial_metrics",
                status=DataStatus.missing,
                latency_ms=elapsed(started),
            )]}
        panel = company_data.panel
        null_count = sum(value is None for row in panel for value in row.values.values())
        return {
            "panel": panel,
            "evidence": financial_evidence(panel),
            "limitations": [f"财务面板包含 {null_count} 个 NULL 指标，未做填补。"] if null_count else [],
            "tool_trace": [ToolTrace(
                tool="get_financial_metrics",
                status=DataStatus.available if panel else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(panel)} 个年度；NULL={null_count}",
            )],
        }

    def _search_company_news(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        if profile is None:
            return {"tool_trace": [ToolTrace(
                tool="search_company_news",
                status=DataStatus.missing,
                latency_ms=elapsed(started),
            )]}
        try:
            records = self.news.list(profile.stock_code)
        except AdapterError as exc:
            return {
                "errors": [issue(exc)],
                "tool_trace": [ToolTrace(
                    tool="search_company_news",
                    status=DataStatus.error,
                    latency_ms=elapsed(started),
                    detail=exc.code,
                )],
            }
        return {
            "news": records,
            "limitations": [] if records else ["未录入该企业有来源新闻，新闻分析分支缺失。"],
            "tool_trace": [ToolTrace(
                tool="search_company_news",
                status=DataStatus.available if records else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(records)} 篇已录入新闻",
            )],
        }

    def _analyze_financial_news(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        records = state.get("news", [])
        evidence = [item for record in records for item in news_evidence(record)]
        request_count = len(records) * 3
        result = {
            "evidence": evidence,
            "limitations": [],
            "tool_trace": [ToolTrace(
                tool="analyze_financial_news",
                status=DataStatus.available if records else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=(
                    f"复用新闻录入时保存的 {request_count} 个 FinCUGE 真实推理结果"
                    if records else "无已录入新闻，不调用模型，不生成新闻分析"
                ),
            )],
        }
        profile = state.get("profile")
        if self.coverage is not None and profile is not None:
            source_coverage = self.coverage.measure(profile.stock_code)
            coverage_id = f"coverage:{profile.company_id}"
            result["source_coverage"] = source_coverage
            result["evidence"] = [*evidence, EvidenceItem(
                evidence_id=coverage_id,
                kind="source_coverage",
                company_id=profile.company_id,
                source="SourceCoverage",
                source_locator=f"SQLite materials/events/company_id={profile.company_id}",
                status=source_coverage.status,
                title=f"{profile.company_name}来源覆盖统计",
                value=source_coverage.model_dump(mode="json"),
                limitations=source_coverage.limitations,
            )]
            if source_coverage.total_material_count and source_coverage.sample_status == "insufficient":
                result["limitations"] = ["来源覆盖样本不足，不能评估整体舆情或经营代表性。"]
        return result

    def _retrieve_documents(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        if profile is None:
            return {"tool_trace": [ToolTrace(
                tool="retrieve_research_documents",
                status=DataStatus.missing,
                latency_ms=elapsed(started),
            )]}
        try:
            documents = self.documents.search(
                state["document_query"],
                state["top_k"],
                company_id=profile.company_id,
            )
        except AdapterError as exc:
            return {
                "errors": [issue(exc)],
                "limitations": ["MinerU 检索失败，文献分支降级。"],
                "tool_trace": [ToolTrace(
                    tool="retrieve_research_documents",
                    status=DataStatus.error,
                    latency_ms=elapsed(started),
                    detail=exc.code,
                )],
            }
        return {
            "documents": documents,
            "evidence": [document_evidence(document) for document in documents],
            "limitations": [] if documents else ["MinerU 未返回可用文献片段。"],
            "tool_trace": [ToolTrace(
                tool="retrieve_research_documents",
                status=DataStatus.available if documents else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(documents)} 条研究知识参考；with_llm=False",
            )],
        }

    def _validate_evidence(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        evidence, issues = validate_evidence(state.get("evidence", []))
        return {
            "validated_evidence": evidence,
            "errors": issues,
            "tool_trace": [ToolTrace(
                tool="validate_evidence",
                status=DataStatus.partial if issues else DataStatus.available,
                latency_ms=elapsed(started),
                detail=f"通过 {len(evidence)} 条；排除 {len(issues)} 条",
            )],
        }

    def _generate_report(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        if state.get("company_data") is None:
            return {"tool_trace": [ToolTrace(
                tool="generate_research_report",
                status=DataStatus.error,
                latency_ms=elapsed(started),
            )]}
        report = build_report(
            trace_id=state["trace_id"],
            company_data=state["company_data"],
            panel=state.get("panel", []),
            news=state.get("news", []),
            documents=state.get("documents", []),
            evidence=state.get("validated_evidence", []),
            tool_trace=state.get("tool_trace", []),
            errors=state.get("errors", []),
            limitations=state.get("limitations", []),
            source_coverage=state.get("source_coverage"),
        )
        return {
            "report": report,
            "tool_trace": [ToolTrace(
                tool="generate_research_report",
                status=report.status,
                latency_ms=elapsed(started),
                detail="evidence_template；未调用外部 LLM",
            )],
        }

    def _validate_citations(self, state: ResearchState) -> dict[str, Any]:
        started = time.perf_counter()
        report = state.get("report")
        if report is None:
            return {"tool_trace": [ToolTrace(
                tool="validate_report_citations",
                status=DataStatus.error,
                latency_ms=elapsed(started),
            )]}
        issues = validate_report_citations(report)
        errors = [*report.errors, *issues]
        updated = report.model_copy(update={"errors": errors})
        updated = updated.model_copy(update={"status": report_status(updated)})
        return {
            "report": updated,
            "errors": issues,
            "tool_trace": [ToolTrace(
                tool="validate_report_citations",
                status=DataStatus.error if issues else DataStatus.available,
                latency_ms=elapsed(started),
                detail=f"引用错误 {len(issues)} 个",
            )],
        }

    def run(
        self,
        query: str,
        trace_id: str,
        top_k: int = 3,
        document_query: str | None = None,
    ) -> ResearchReport:
        state = self.graph.invoke({
            "query": query,
            "trace_id": trace_id,
            "document_query": document_query or DEFAULT_DOCUMENT_QUERY,
            "top_k": top_k,
            "evidence": [],
            "errors": [],
            "limitations": [],
            "tool_trace": [],
        })
        report = state.get("report")
        if report is None:
            raise AdapterError("EFDW", "not_found", "无法确认企业，未生成研究报告")
        return report.model_copy(update={
            "tool_trace": state.get("tool_trace", report.tool_trace),
        })

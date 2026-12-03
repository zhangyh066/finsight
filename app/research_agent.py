import time
from operator import add
from typing import Annotated, Any, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.adapters.errors import AdapterError
from app.schemas import (
    AdapterIssue,
    CompanyProfile,
    DataStatus,
    EvidencePlan,
    EvidenceItem,
    FinancialMetrics,
    ResearchAskRequest,
    ResearchResponse,
    SourceCoverage,
    ToolTrace,
)
from app.services.answer_builder import AnswerBuilder
from app.services.claim_validation import ClaimValidator
from app.services.company_resolver import CompanyFinancialData, CompanyResolver
from app.services.coverage import SourceCoverageService
from app.services.documents import DocumentService
from app.services.evidence import company_evidence, document_evidence, financial_evidence, news_evidence
from app.services.evidence_registry import EvidenceRegistry
from app.services.news import NewsService
from app.services.question_parser import METRIC_ALIASES, ResearchQuestionParser
from app.services.research_claims import ResearchClaimBuilder


class ResearchAgentState(TypedDict, total=False):
    trace_id: str
    request: ResearchAskRequest
    plan: EvidencePlan
    profile: CompanyProfile
    company_data: CompanyFinancialData
    registry: EvidenceRegistry
    coverage: SourceCoverage
    claims: list
    response: ResearchResponse
    top_k: int
    retrieval_round: int
    tool_trace: Annotated[list[ToolTrace], add]
    errors: Annotated[list[AdapterIssue], add]
    limitations: Annotated[list[str], add]


def elapsed(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


class ResearchAgent:
    def __init__(
        self,
        companies: CompanyResolver,
        news: NewsService,
        documents: DocumentService,
        coverage: SourceCoverageService | None,
        parser: ResearchQuestionParser | None = None,
    ):
        self.companies = companies
        self.news = news
        self.documents = documents
        self.coverage = coverage
        self.parser = parser or ResearchQuestionParser()
        self.graph = self._build_graph()

    def _build_graph(self):
        graph = StateGraph(ResearchAgentState)
        graph.add_node("parse_question", self._parse_question)
        graph.add_node("resolve_company", self._resolve_company)
        graph.add_node("collect_efdw", self._collect_efdw)
        graph.add_node("collect_materials", self._collect_materials)
        graph.add_node("retrieve_documents", self._retrieve_documents)
        graph.add_node("build_claims", self._build_claims)
        graph.add_node("validate_claims", self._validate_claims)
        graph.add_node("render_answer", self._render_answer)
        graph.add_edge(START, "parse_question")
        graph.add_edge("parse_question", "resolve_company")
        graph.add_edge("resolve_company", "collect_efdw")
        graph.add_edge("collect_efdw", "collect_materials")
        graph.add_edge("collect_materials", "retrieve_documents")
        graph.add_edge("retrieve_documents", "build_claims")
        graph.add_edge("build_claims", "validate_claims")
        graph.add_edge("validate_claims", "render_answer")
        graph.add_edge("render_answer", END)
        return graph.compile()

    def run(self, request: ResearchAskRequest) -> ResearchResponse:
        trace_id = uuid4().hex
        state = self.graph.invoke({
            "trace_id": trace_id,
            "registry": EvidenceRegistry(),
            "tool_trace": [],
            "errors": [],
            "limitations": [],
            "top_k": request.top_k,
            "retrieval_round": 0,
            "request": request,
        })
        return state["response"]

    def _parse_question(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        request = state["request"]
        plan = self.parser.parse(
            question=request.question,
            company_query=request.company_query,
            period_start=request.period_start,
            period_end=request.period_end,
            source_types=request.source_types,
        )
        return {
            "plan": plan,
            "tool_trace": [ToolTrace(
                tool="parse_question",
                status=DataStatus.needs_input if plan.question.missing_inputs else DataStatus.available,
                latency_ms=elapsed(started),
                detail=plan.question.question_type.value,
            )],
        }

    def _resolve_company(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        plan = state["plan"]
        if plan.question.missing_inputs:
            return {"tool_trace": [ToolTrace(
                tool="resolve_company",
                status=DataStatus.needs_input,
                latency_ms=elapsed(started),
            )]}
        try:
            result = self.companies.resolve(plan.question.company_query)
        except AdapterError as exc:
            return {
                "errors": [AdapterIssue(source=exc.source, code=exc.code, message=exc.message)],
                "tool_trace": [ToolTrace(
                    tool="resolve_company",
                    status=DataStatus.error,
                    latency_ms=elapsed(started),
                    detail=exc.code,
                )],
            }
        if result is None:
            return {
                "limitations": ["EFDW 未返回可确认企业，未生成研究回答。"],
                "tool_trace": [ToolTrace(
                    tool="resolve_company",
                    status=DataStatus.missing,
                    latency_ms=elapsed(started),
                )],
            }
        return {
            "profile": result.profile,
            "company_data": result,
            "tool_trace": [ToolTrace(
                tool="resolve_company",
                status=DataStatus.available,
                latency_ms=elapsed(started),
                detail=result.profile.company_id,
            )],
        }

    def _collect_efdw(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        if profile is None:
            return {"tool_trace": [ToolTrace(
                tool="collect_efdw", status=DataStatus.missing, latency_ms=elapsed(started)
            )]}
        registry = state["registry"]
        company_data = state["company_data"]
        evidence = [company_evidence(profile)]
        for requirement in state["plan"].requirements:
            if requirement.source != "EFDW" or requirement.evidence_kind != "financial_metric":
                continue
            rows = self._filter_panel(
                company_data.panel,
                requirement.metrics,
                requirement.period_start,
                requirement.period_end,
                state["plan"].question.question,
            )
            evidence.extend(financial_evidence(rows))
        registry.register_all(evidence)
        return {
            "tool_trace": [ToolTrace(
                tool="collect_efdw",
                status=DataStatus.available,
                latency_ms=elapsed(started),
                detail=f"{len(evidence)} 条公司与财务证据",
            )],
        }

    @staticmethod
    def _filter_panel(
        panel: list[FinancialMetrics],
        metrics: list[str],
        period_start: int | None,
        period_end: int | None,
        question: str,
    ) -> list[FinancialMetrics]:
        rows = panel
        if period_start is not None and period_end is not None:
            start = period_start
            if start == period_end and any(marker in question for marker in ["变化", "增长", "下降", "趋势", "如何"]):
                start -= 1
            rows = [row for row in rows if start <= row.year <= period_end]
        else:
            years = sorted({row.year for row in rows})
            rows = [row for row in rows if row.year in years[-2:]]
        filtered = []
        for row in rows:
            values = {key: value for key, value in row.values.items() if key in metrics}
            filtered.append(row.model_copy(update={
                "values": values,
                "units": {key: value for key, value in row.units.items() if key in metrics},
            }))
        return filtered

    def _collect_materials(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        if profile is None:
            return {"tool_trace": [ToolTrace(
                tool="collect_materials", status=DataStatus.missing, latency_ms=elapsed(started)
            )]}
        registry = state["registry"]
        try:
            records = self.news.list(profile.stock_code)
            selected = []
            for requirement in state["plan"].requirements:
                if requirement.source != "SQLite" or requirement.evidence_kind != "news_article":
                    continue
                for record in records:
                    article = record.article
                    if requirement.source_types and article.source_type not in requirement.source_types:
                        continue
                    if requirement.document_types and article.document_type not in requirement.document_types:
                        continue
                    if not self._period_match(article, requirement.period_start, requirement.period_end):
                        continue
                    selected.append(record)
            selected = list({record.article.news_id: record for record in selected}.values())
            for record in selected:
                registry.register_all(news_evidence(record))
            coverage = self.coverage.measure(profile.stock_code) if self.coverage else None
            if coverage is not None:
                registry.register(EvidenceItem(
                    evidence_id=f"coverage:{profile.company_id}",
                    kind="source_coverage",
                    company_id=profile.company_id,
                    source="SourceCoverage",
                    source_locator=f"SQLite materials/events/company_id={profile.company_id}",
                    status=coverage.status,
                    title=f"{profile.company_name}来源覆盖统计",
                    value=coverage.model_dump(mode="json"),
                    limitations=coverage.limitations,
                ))
        except AdapterError as exc:
            return {
                "errors": [AdapterIssue(source=exc.source, code=exc.code, message=exc.message)],
                "limitations": ["材料库查询失败，材料分支降级。"],
                "tool_trace": [ToolTrace(
                    tool="collect_materials", status=DataStatus.error, latency_ms=elapsed(started), detail=exc.code
                )],
            }
        return {
            "coverage": coverage,
            "tool_trace": [ToolTrace(
                tool="collect_materials",
                status=DataStatus.available if selected else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(selected)} 份匹配材料；含来源覆盖",
            )],
        }

    @staticmethod
    def _period_match(article, period_start: int | None, period_end: int | None) -> bool:
        if period_start is None or period_end is None:
            return True
        years = [article.published_at.year]
        if article.reporting_period:
            years.extend(int(year) for year in __import__("re").findall(r"20\d{2}", article.reporting_period))
        return any(period_start <= year <= period_end for year in years)

    def _retrieve_documents(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        requirements = [
            requirement for requirement in state["plan"].requirements
            if requirement.source == "MinerU" and requirement.evidence_kind == "research_reference"
        ]
        if profile is None or not requirements:
            return {"tool_trace": [ToolTrace(
                tool="retrieve_documents", status=DataStatus.missing, latency_ms=elapsed(started)
            )]}
        registry = state["registry"]
        queries = [state["plan"].question.question]
        try:
            documents = self.documents.search(
                queries[0], state["top_k"], company_id=profile.company_id
            )
            retrieval_round = 0
            if not documents and any(requirement.required for requirement in requirements):
                aliases = [
                    alias
                    for metric in state["plan"].question.metrics
                    for alias in METRIC_ALIASES.get(metric, [])
                ]
                supplemental = " ".join(aliases) + " 研究方法 指标计算"
                documents = self.documents.search(
                    supplemental.strip(), state["top_k"], company_id=profile.company_id
                )
                retrieval_round = 1
                queries.append(supplemental.strip())
            registry.register_all(document_evidence(document) for document in documents)
        except AdapterError as exc:
            return {
                "errors": [AdapterIssue(source=exc.source, code=exc.code, message=exc.message)],
                "limitations": ["MinerU 检索失败，研究方法分支降级。"],
                "tool_trace": [ToolTrace(
                    tool="retrieve_documents", status=DataStatus.error, latency_ms=elapsed(started), detail=exc.code
                )],
            }
        return {
            "retrieval_round": retrieval_round,
            "tool_trace": [ToolTrace(
                tool="retrieve_documents",
                status=DataStatus.available if documents else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(documents)} 条研究参考；检索次数 {len(queries)}；with_llm=False",
            )],
        }

    def _build_claims(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        profile = state.get("profile")
        if profile is None or state["plan"].question.missing_inputs:
            return {"claims": [], "tool_trace": [ToolTrace(
                tool="build_claims", status=DataStatus.missing, latency_ms=elapsed(started)
            )]}
        claims = ResearchClaimBuilder(state["registry"], profile).build(state["plan"])
        return {
            "claims": claims,
            "tool_trace": [ToolTrace(
                tool="build_claims",
                status=DataStatus.available if claims else DataStatus.missing,
                latency_ms=elapsed(started),
                detail=f"{len(claims)} 个类型化结论",
            )],
        }

    def _validate_claims(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        claims = ClaimValidator(state["registry"]).validate_many(state.get("claims", []))
        return {
            "claims": claims,
            "tool_trace": [ToolTrace(
                tool="validate_claims",
                status=DataStatus.available,
                latency_ms=elapsed(started),
                detail=f"supported={sum(c.support_status.value == 'supported' for c in claims)}; "
                       f"conflicting={sum(c.support_status.value == 'conflicting' for c in claims)}; "
                       f"unknown={sum(c.claim_type.value == 'unknown' for c in claims)}",
            )],
        }

    def _render_answer(self, state: ResearchAgentState) -> dict[str, Any]:
        started = time.perf_counter()
        trace = ToolTrace(
            tool="render_answer",
            status=DataStatus.available,
            latency_ms=elapsed(started),
            detail="evidence_template；无外部 LLM",
        )
        response = AnswerBuilder(state["registry"]).build(
            plan=state["plan"],
            profile=state.get("profile"),
            claims=state.get("claims", []),
            coverage=state.get("coverage"),
            tool_trace=[*state.get("tool_trace", []), trace],
            errors=state.get("errors", []),
            limitations=state.get("limitations", []),
            trace_id=state["trace_id"],
        )
        return {"response": response}

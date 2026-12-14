from contextlib import asynccontextmanager
from datetime import datetime
from uuid import uuid4

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import AnyHttpUrl, ValidationError

from app.adapters.efdw_client import EFDWAdapter
from app.adapters.errors import AdapterError
from app.adapters.fincuge_client import FinCUGEAdapter
from app.adapters.mineru_client import MinerUAdapter
from app.adapters.news_store import NewsStore
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.config import settings
from app.schemas import (
    AccessBasis,
    AdapterIssue,
    CompanyFinancialProfile,
    CompanyProfile,
    ContentRights,
    ContentScope,
    DataStatus,
    DocumentSearchRequest,
    EventAssignment,
    EventCandidate,
    EventCluster,
    EventStatus,
    HealthResponse,
    MaterialInput,
    NewsInput,
    NewsRecord,
    ResearchReport,
    ResearchRequest,
    ResearchAskRequest,
    ResearchResponse,
    ResponseEnvelope,
    RetrievedDocument,
    SourceCoverage,
    SourceGroupAssignment,
    SourceIndependence,
    SourceType,
    VerificationStatus,
    utc_now,
)
from app.services.company_resolver import CompanyResolver
from app.services.coverage import SourceCoverageService
from app.services.documents import DocumentService
from app.services.evidence import (
    company_evidence,
    document_evidence,
    financial_evidence,
    news_evidence,
)
from app.services.health import check_health
from app.services.news import NewsService
from app.services.relations import MaterialRelationService
from app.services.uploads import SecureUploadService
from app.orchestrator import ResearchOrchestrator
from app.research_agent import ResearchAgent
from app.finsight.briefing_store import BriefingRepository, PostgresBriefingRepository
from app.finsight.briefings import FinSightBriefingService
from app.finsight.akshare_feeds import AKSHARE_FEEDS, AkShareFeedService
from app.finsight.companies import FinSightCompanyService
from app.finsight.company_store import CompanyRepository
from app.finsight.models import CollectionRun
from app.finsight.agent import FinSightAgent
from app.finsight.conversation import QwenBaseQueryRewriter
from app.finsight.agent_store import AgentRepository, PostgresAgentRepository
from app.finsight.agent_tools import AgentTools
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.evaluation_service import FinSightEvaluationService
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.fetcher import HttpxFeedFetcher
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.router import create_finsight_router
from app.finsight.scheduler import FinSightScheduler
from app.finsight.scheduler_store import PostgresSchedulerRepository, SchedulerRepository
from app.finsight.pgvector_retrieval import PgVectorRetrieval
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.retrieval import BgeNewsRetrieval
from app.finsight.stock_news import AkShareStockNewsService
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import PostgresTopicRepository, TopicRepository
from app.finsight.topics import FinSightTopicService

@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        if settings.finsight_schedule_enabled:
            await run_in_threadpool(finsight_scheduler.start)
        yield
    finally:
        await run_in_threadpool(finsight_scheduler.stop)


app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    version=settings.app_version,
    description="只读整合 EFDW、FinCUGE 与 MinerU 的证据驱动金融情报平台。",
)

company_resolver = CompanyResolver(EFDWAdapter(
    settings.efdw_base_url,
    settings.http_timeout_seconds,
))
if settings.news_store_backend == "sqlite":
    news_store = SQLiteNewsStore(settings.news_db_path)
elif settings.news_store_backend == "jsonl":
    news_store = NewsStore(settings.data_dir)
else:
    raise ValueError("FIP_NEWS_STORE 仅支持 sqlite 或 jsonl")

fincuge_adapter = FinCUGEAdapter(
    settings.fincuge_base_url,
    settings.fincuge_timeout_seconds,
)
news_service = NewsService(
    company_resolver,
    fincuge_adapter,
    news_store,
)
relation_service = (
    MaterialRelationService(news_store)
    if isinstance(news_store, SQLiteNewsStore)
    else None
)
coverage_service = (
    SourceCoverageService(news_store)
    if isinstance(news_store, SQLiteNewsStore)
    else None
)
upload_service = SecureUploadService(settings.data_dir / "uploads")
document_service = DocumentService(MinerUAdapter(
    settings.mineru_root,
    settings.mineru_python,
    settings.mineru_timeout_seconds,
))
research_orchestrator = ResearchOrchestrator(
    company_resolver,
    news_service,
    document_service,
    coverage_service,
)
research_agent = ResearchAgent(
    company_resolver,
    news_service,
    document_service,
    coverage_service,
)


@app.exception_handler(AdapterError)
def adapter_error_handler(request: Request, exc: AdapterError) -> JSONResponse:
    envelope = ResponseEnvelope(
        status=DataStatus.error,
        errors=[AdapterIssue(source=exc.source, code=exc.code, message=exc.message)],
        trace_id=uuid4().hex,
    )
    if exc.code == "not_found":
        status_code = 404
    elif exc.code in {"event_conflict", "event_company_conflict", "event_membership_conflict", "origin_conflict", "syndication_conflict"}:
        status_code = 409
    elif exc.code in {"file_too_large", "text_too_large"}:
        status_code = 413
    elif exc.code in {
        "content_rights_required",
        "invalid_file_type",
        "invalid_encoding",
        "empty_file",
        "unsafe_path",
    }:
        status_code = 400
    else:
        status_code = 503
    return JSONResponse(
        status_code=status_code,
        content=jsonable_encoder(envelope),
    )


@app.exception_handler(ValidationError)
def metadata_validation_handler(request: Request, exc: ValidationError) -> JSONResponse:
    envelope = ResponseEnvelope(
        status=DataStatus.error,
        errors=[AdapterIssue(
            source="Platform",
            code="invalid_metadata",
            message="材料元数据校验失败，请检查来源组、核查说明和权限字段",
        )],
        trace_id=uuid4().hex,
    )
    return JSONResponse(status_code=400, content=jsonable_encoder(envelope))


def relations() -> MaterialRelationService:
    if relation_service is None:
        raise AdapterError("Platform", "feature_unavailable", "事件关联需要 SQLite Repository")
    return relation_service


def coverage() -> SourceCoverageService:
    if coverage_service is None:
        raise AdapterError("Platform", "feature_unavailable", "来源覆盖统计需要 SQLite Repository")
    return coverage_service


@app.get("/api/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    return check_health()


@app.get(
    "/api/companies/resolve",
    response_model=ResponseEnvelope[CompanyProfile],
    tags=["companies"],
)
def resolve_company(q: str = Query(min_length=1, max_length=100)):
    trace_id = uuid4().hex
    result = company_resolver.resolve(q)
    if result is None:
        return ResponseEnvelope(
            status=DataStatus.missing,
            limitations=["EFDW 未返回可确认的企业，请检查名称或改用六位股票代码。"],
            trace_id=trace_id,
        )
    profile = result.profile
    needs_confirmation = profile.resolution.match_type in {"Substring Match", "Fuzzy Match"}
    return ResponseEnvelope(
        status=DataStatus.partial if needs_confirmation else DataStatus.available,
        data=profile,
        company=profile,
        evidence=[company_evidence(profile)],
        limitations=["该结果来自 EFDW 子串/模糊匹配，使用前请确认企业。"] if needs_confirmation else [],
        trace_id=trace_id,
    )


@app.get(
    "/api/companies/{stock_code}/profile",
    response_model=ResponseEnvelope[CompanyFinancialProfile],
    tags=["companies"],
)
def company_profile(stock_code: str):
    trace_id = uuid4().hex
    result = company_resolver.get(stock_code)
    evidence = [company_evidence(result.profile), *financial_evidence(result.panel)]
    null_count = sum(value is None for row in result.panel for value in row.values.values())
    limitations = []
    if null_count:
        limitations.append(f"财务面板包含 {null_count} 个 NULL 指标；NULL 不等于 0，未做填补。")
    return ResponseEnvelope(
        status=DataStatus.available if result.panel else DataStatus.missing,
        data=CompanyFinancialProfile(profile=result.profile, panel=result.panel),
        company=result.profile,
        evidence=evidence,
        limitations=limitations,
        trace_id=trace_id,
    )


@app.post(
    "/api/news/analyze",
    response_model=ResponseEnvelope[NewsRecord],
    tags=["news"],
)
def analyze_news(news_input: NewsInput):
    record = news_service.analyze(news_input)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=record,
        evidence=news_evidence(record),
        limitations=[record.analysis.interpretation_boundary],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/news/upload",
    response_model=ResponseEnvelope[NewsRecord],
    tags=["news"],
)
async def upload_news(
    file: UploadFile = File(...),
    stock_code: str = Form(pattern=r"^\d{6}$"),
    title: str = Form(min_length=1, max_length=300),
    source: str = Form(min_length=1, max_length=200),
    published_at: datetime = Form(...),
    published_at_precision: str = Form(default="datetime", pattern=r"^(date|datetime)$"),
    url: AnyHttpUrl = Form(...),
    event_type: str = Form(default="无", max_length=50),
):
    text = await upload_service.read_text(file)
    news_input = NewsInput(
        stock_code=stock_code,
        title=title,
        text=text,
        source=source,
        published_at=published_at,
        published_at_precision=published_at_precision,
        url=url,
        event_type=event_type,
        collection_method="file_import",
    )
    record = await run_in_threadpool(news_service.analyze, news_input)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=record,
        evidence=news_evidence(record),
        limitations=[record.analysis.interpretation_boundary],
        trace_id=uuid4().hex,
    )


@app.get("/api/news", response_model=ResponseEnvelope[list[NewsRecord]], tags=["news"])
def list_news(stock_code: str | None = Query(default=None, pattern=r"^\d{6}$")):
    records = news_service.list(stock_code)
    return ResponseEnvelope(
        status=DataStatus.available if records else DataStatus.missing,
        data=records,
        evidence=[item for record in records for item in news_evidence(record)],
        limitations=["平台没有实时新闻源；仅展示用户已录入且带原始链接的新闻。"],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/documents/search",
    response_model=ResponseEnvelope[list[RetrievedDocument]],
    tags=["documents"],
)
def search_documents(search_input: DocumentSearchRequest):
    documents = document_service.search(search_input.query, search_input.top_k)
    return ResponseEnvelope(
        status=DataStatus.available if documents else DataStatus.missing,
        data=documents,
        evidence=[document_evidence(document) for document in documents],
        limitations=[
            "当前为 13 篇金融学术文献的 2,636 块离线索引，仅作研究知识参考。",
            "检索结果不等同于上市公司公告、研报或企业事件证据。",
        ],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/research/report",
    response_model=ResponseEnvelope[ResearchReport],
    tags=["research"],
)
def generate_research_report(research_input: ResearchRequest):
    trace_id = uuid4().hex
    report = research_orchestrator.run(
        query=research_input.query,
        trace_id=trace_id,
        top_k=research_input.top_k,
        document_query=research_input.document_query,
    )
    return ResponseEnvelope(
        status=report.status,
        data=report,
        company=report.company,
        evidence=report.evidence,
        errors=report.errors,
        limitations=report.limitations,
        trace_id=trace_id,
    )


@app.get("/api/materials", response_model=ResponseEnvelope[list[NewsRecord]], tags=["materials"])
def list_materials(stock_code: str | None = Query(default=None, pattern=r"^\d{6}$")):
    records = news_service.list(stock_code)
    return ResponseEnvelope(
        status=DataStatus.available if records else DataStatus.missing,
        data=records,
        evidence=[item for record in records for item in news_evidence(record)],
        limitations=["材料按各自来源、权限和核查状态展示，不代表事实已独立证实。"],
        trace_id=uuid4().hex,
    )


@app.put(
    "/api/materials/{news_id}/source-group",
    response_model=ResponseEnvelope[NewsRecord],
    tags=["materials"],
)
def assign_source_group(news_id: str, assignment: SourceGroupAssignment):
    relations().assign_source_group(news_id, assignment)
    record = news_service.get(news_id)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=record,
        evidence=news_evidence(record),
        limitations=["来源组归属由核查依据确定，不代表材料中的事实已经独立验证。"],
        trace_id=uuid4().hex,
    )


@app.get(
    "/api/events/candidates",
    response_model=ResponseEnvelope[list[EventCandidate]],
    tags=["events"],
)
def detect_event_candidates(stock_code: str = Query(pattern=r"^\d{6}$")):
    candidates = relations().detect_candidates(stock_code)
    return ResponseEnvelope(
        status=DataStatus.available if candidates else DataStatus.missing,
        data=candidates,
        limitations=["标题相似只形成候选；候选事件不参与正式重复率统计。"],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/events/candidate",
    response_model=ResponseEnvelope[EventCluster],
    tags=["events"],
)
def create_candidate_event(assignment: EventAssignment):
    event = relations().create_candidate_event(assignment.news_ids, assignment.verification_notes)
    return ResponseEnvelope(
        status=DataStatus.partial,
        data=event,
        limitations=["候选事件尚未确认，不参与正式重复率统计。"],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/events/confirm",
    response_model=ResponseEnvelope[EventCluster],
    tags=["events"],
)
def confirm_event(assignment: EventAssignment):
    event = relations().confirm_event(assignment.news_ids, assignment.verification_notes)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=event,
        limitations=["事件确认和多源表述一致不等于其中事实已经独立证实。"],
        trace_id=uuid4().hex,
    )


@app.get("/api/events", response_model=ResponseEnvelope[list[EventCluster]], tags=["events"])
def list_events(
    stock_code: str | None = Query(default=None, pattern=r"^\d{6}$"),
    status: EventStatus | None = None,
):
    events = relations().list_events(stock_code)
    if status is not None:
        events = [event for event in events if event.status == status]
    return ResponseEnvelope(
        status=DataStatus.available if events else DataStatus.missing,
        data=events,
        limitations=["候选、待核查和已确认事件分别展示，不将事件关联作为事实证明。"],
        trace_id=uuid4().hex,
    )


@app.get(
    "/api/source-coverage/{stock_code}",
    response_model=ResponseEnvelope[SourceCoverage],
    tags=["source-coverage"],
)
def source_coverage(stock_code: str):
    result = coverage().measure(stock_code)
    return ResponseEnvelope(
        status=result.status,
        data=result,
        limitations=result.limitations,
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/materials/analyze",
    response_model=ResponseEnvelope[NewsRecord],
    tags=["materials"],
)
def analyze_material(material_input: MaterialInput):
    record = news_service.analyze(material_input)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=record,
        evidence=news_evidence(record),
        limitations=[
            record.analysis.interpretation_boundary,
            "来源类型、独立性和核查状态分别保存，不代表材料事实已经独立验证。",
        ],
        trace_id=uuid4().hex,
    )


@app.post(
    "/api/materials/upload",
    response_model=ResponseEnvelope[NewsRecord],
    tags=["materials"],
)
async def upload_material(
    file: UploadFile = File(...),
    stock_code: str = Form(pattern=r"^\d{6}$"),
    title: str = Form(min_length=1, max_length=300),
    source: str = Form(min_length=1, max_length=200),
    published_at: datetime = Form(...),
    url: AnyHttpUrl = Form(...),
    published_at_precision: str = Form(default="datetime", pattern=r"^(date|datetime)$"),
    event_type: str = Form(default="无", max_length=50),
    source_name: str | None = Form(default=None, max_length=200),
    source_type: SourceType = Form(default=SourceType.user_provided),
    publisher: str | None = Form(default=None, max_length=200),
    original_url: AnyHttpUrl | None = Form(default=None),
    access_basis: AccessBasis = Form(default=AccessBasis.user_supplied),
    content_rights: ContentRights = Form(default=ContentRights.unknown),
    source_independence: SourceIndependence = Form(default=SourceIndependence.unknown),
    verification_status: VerificationStatus = Form(default=VerificationStatus.unverified),
    verification_notes: str | None = Form(default=None, max_length=2000),
    source_group_id: str | None = Form(default=None, max_length=200),
    event_id: str | None = Form(default=None, max_length=200),
    origin_publisher: str | None = Form(default=None, max_length=200),
    syndication_of: str | None = Form(default=None, max_length=200),
    content_scope: ContentScope = Form(default=ContentScope.full_text),
    document_type: str | None = Form(default=None, max_length=100),
    document_id: str | None = Form(default=None, max_length=200),
    case_number: str | None = Form(default=None, max_length=200),
    reporting_period: str | None = Form(default=None, max_length=50),
):
    text = await upload_service.read_text(file)
    material_input = MaterialInput(
        stock_code=stock_code,
        title=title,
        text=text,
        source=source,
        published_at=published_at,
        published_at_precision=published_at_precision,
        url=url,
        event_type=event_type,
        source_name=source_name,
        source_type=source_type,
        publisher=publisher,
        original_url=original_url,
        access_basis=access_basis,
        content_rights=content_rights,
        source_independence=source_independence,
        verification_status=verification_status,
        verification_notes=verification_notes,
        source_group_id=source_group_id,
        event_id=event_id,
        origin_publisher=origin_publisher,
        syndication_of=syndication_of,
        content_scope=content_scope,
        collection_method="file_import",
        document_type=document_type,
        document_id=document_id,
        case_number=case_number,
        reporting_period=reporting_period,
    )
    record = await run_in_threadpool(news_service.analyze, material_input)
    return ResponseEnvelope(
        status=DataStatus.available,
        data=record,
        evidence=news_evidence(record),
        limitations=[
            record.analysis.interpretation_boundary,
            "上传材料按声明的来源、权限和核查状态保存，不代表事实已经独立验证。",
        ],
        trace_id=uuid4().hex,
    )


@app.post("/api/research/ask", response_model=ResearchResponse, tags=["research-agent"])
def ask_research_agent(research_input: ResearchAskRequest):
    return research_agent.run(research_input)


finsight_store = SQLiteFinSightStore(settings.finsight_db_path)
finsight_companies = CompanyRepository(finsight_store)
finsight_stock_news = AkShareStockNewsService(finsight_store, companies=finsight_companies)
finsight_company_service = FinSightCompanyService(finsight_companies, finsight_stock_news)
finsight_akshare_feeds = AkShareFeedService(finsight_store)


def collect_watchlist() -> CollectionRun:
    batch = finsight_company_service.collect(limit=10)
    runs = batch.runs
    return CollectionRun(
        run_id=batch.batch_id,
        source_id="company_watchlist",
        feed_id="company_watchlist",
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        status=batch.status,
        fetched_count=sum(run.fetched_count for run in runs),
        accepted_count=sum(run.accepted_count for run in runs),
        inserted_count=batch.inserted_count,
        updated_count=batch.updated_count,
        unchanged_count=batch.unchanged_count,
        skipped_count=sum(run.skipped_count for run in runs),
        error_count=len(batch.errors),
        errors=batch.errors,
        limitations=batch.limitations,
    )


extended_collectors = {
    definition.source.feed_id: (
        lambda feed_id=definition.source.feed_id, limit=min(20, definition.source.max_items):
        finsight_akshare_feeds.collect(feed_id, limit)
    )
    for definition in AKSHARE_FEEDS if definition.supported
}
extended_collectors["company_watchlist"] = collect_watchlist
finsight_fetcher = HttpxFeedFetcher(settings.finsight_http_timeout_seconds)
if settings.finsight_scheduler_store == "postgres":
    scheduler_repository = PostgresSchedulerRepository(settings.finsight_pg_dsn)
elif settings.finsight_scheduler_store == "sqlite":
    scheduler_repository = SchedulerRepository(settings.finsight_db_path)
else:
    raise ValueError("FIP_FINSIGHT_SCHEDULER_STORE 仅支持 sqlite 或 postgres")
finsight_scheduler = FinSightScheduler(
    FinSightIngestionService(finsight_store, finsight_fetcher),
    scheduler_repository,
    enabled=settings.finsight_schedule_enabled,
    interval_minutes=settings.finsight_collect_interval_minutes,
    collectors=extended_collectors,
)
finsight_retrieval = BgeNewsRetrieval(
    settings.mineru_root,
    settings.mineru_python,
    settings.data_dir,
    settings.finsight_retrieval_timeout_seconds,
)
if settings.finsight_retrieval_backend == "pgvector":
    postgres_store = PgVectorNewsStore(settings.finsight_pg_dsn)
    postgres_store.initialize()
    finsight_retrieval = PgVectorRetrieval(postgres_store, finsight_retrieval)
elif settings.finsight_retrieval_backend != "file":
    raise ValueError("FIP_FINSIGHT_RETRIEVAL_BACKEND 仅支持 file 或 pgvector")
finsight_events = FinSightEventService(
    EventRepository(finsight_store),
    settings.data_dir / "finsight_news_index",
)
if settings.finsight_agent_store == "postgres":
    agent_repository = PostgresAgentRepository(finsight_store, settings.finsight_pg_dsn)
elif settings.finsight_agent_store == "sqlite":
    agent_repository = AgentRepository(finsight_store)
else:
    raise ValueError("FIP_FINSIGHT_AGENT_STORE 仅支持 sqlite 或 postgres")
finsight_agent = FinSightAgent(
    agent_repository,
    AgentTools(finsight_store, finsight_retrieval, finsight_events),
    utc_now,
    companies=finsight_companies,
    query_rewriter=QwenBaseQueryRewriter(
        fincuge_adapter, enabled=settings.fincuge_base_rewrite_enabled
    ),
)
if settings.finsight_topic_store == "postgres":
    topic_repository = PostgresTopicRepository(finsight_store, TOPIC_DEFINITIONS, settings.finsight_pg_dsn)
elif settings.finsight_topic_store == "sqlite":
    topic_repository = TopicRepository(finsight_store, TOPIC_DEFINITIONS)
else:
    raise ValueError("FIP_FINSIGHT_TOPIC_STORE 仅支持 sqlite 或 postgres")
finsight_topics = FinSightTopicService(
    topic_repository,
    finsight_events,
)
if settings.finsight_briefing_store == "postgres":
    briefing_repository = PostgresBriefingRepository(finsight_store, settings.finsight_pg_dsn)
elif settings.finsight_briefing_store == "sqlite":
    briefing_repository = BriefingRepository(finsight_store)
else:
    raise ValueError("FIP_FINSIGHT_BRIEFING_STORE 仅支持 sqlite 或 postgres")
finsight_briefings = FinSightBriefingService(
    briefing_repository,
    finsight_events,
    finsight_topics,
)
finsight_evaluation = FinSightEvaluationService(
    finsight_store,
    EvaluationRepository(settings.data_dir / "evaluation.db"),
)
app.include_router(create_finsight_router(
    finsight_store,
    finsight_fetcher,
    fincuge_adapter,
    finsight_retrieval,
    finsight_events,
    finsight_agent,
    finsight_topics,
    finsight_briefings,
    scheduler=finsight_scheduler,
    evaluation=finsight_evaluation,
    companies=finsight_companies,
    recover_interrupted_on_startup=True,
    akshare_feeds=finsight_akshare_feeds,
))

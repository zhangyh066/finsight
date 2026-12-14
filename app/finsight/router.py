import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Path, Query
from fastapi.responses import HTMLResponse

from app.finsight.agent import FinSightAgent
from app.finsight.agent_store import AgentRepository
from app.finsight.akshare_feeds import AKSHARE_FEEDS, AkShareFeedService, source_view
from app.finsight.analysis import FinSightAnalysisService
from app.finsight.companies import FinSightCompanyService
from app.finsight.company_store import CompanyRepository
from app.finsight.cninfo_disclosure import CninfoDisclosureService
from app.finsight.event_store import EventError
from app.finsight.evaluation_service import EvaluationError
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.maintenance import CORE_STEPS, run_maintenance
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.playbooks import ResearchPlaybookPlanner
from app.finsight.research_project import ResearchProjectService
from app.finsight.research_run import ResearchRunService
from app.finsight.stock_news import AkShareStockNewsService
from app.finsight.models import (
    AgentAskRequest,
    AgentResponse,
    AgentToolTrace,
    AkShareCollectionRequest,
    Briefing,
    BriefingRequest,
    AnalysisBatchRequest,
    AnalysisRun,
    AnalysisStats,
    CandidateRun,
    CollectionRun,
    CompanyCollectionBatch,
    DisclosureCollectionRequest,
    CompanyCollectionRequest,
    CompanyNewsResponse,
    CompanyWatchItem,
    CompanyWatchRequest,
    EventCandidate,
    EventDetail,
    EventEvaluationReport,
    EventReviewRequest,
    EventReviewResponse,
    EvaluationHistoryResponse,
    EvaluationQueueResponse,
    EvaluationReport,
    EvaluationReviewRequest,
    EvaluationReviewResponse,
    EvaluationSampleRequest,
    EvaluationSampleResponse,
    FinSightStats,
    NewsAnalysisResponse,
    NewsItem,
    NewsListResponse,
    RetrievalResponse,
    RetrievalStatus,
    ResearchBoardRequest,
    ResearchBoardResponse,
    ResearchBoardSummary,
    ResearchAnnotationRequest,
    ResearchArtifactRequest,
    ResearchArtifactResponse,
    ResearchCompareRequest,
    ResearchCompareResponse,
    ResearchProjectResponse,
    ResearchProjectSummary,
    ResearchRunRequest,
    ResearchRunResponse,
    ResearchSnapshotCompareRequest,
    ResearchSnapshotDiffResponse,
    SchedulerRunResult,
    SchedulerStatus,
    SchedulerToggleRequest,
    SimulatedEvaluationReport,
    SimulatedReviewRunRequest,
    SourceConfig,
    StockNewsCollectionRequest,
    TopicBuildRun,
    TopicDetail,
    TopicSummary,
    TopicTrendPoint,
)
from app.finsight.retrieval import RetrievalError
from app.finsight.scheduler import SchedulerBusyError, SchedulerDisabledError
from app.finsight.simulated_evaluation import SimulatedEvaluationService
from app.finsight.topic_definitions import TOPIC_BY_ID
from app.finsight.topics import TopicError
from app.finsight.sources import SOURCES, get_source, known_feed_id


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise HTTPException(status_code=422, detail="时间过滤参数必须包含时区")
    return value.astimezone(timezone.utc)


def create_finsight_router(
    store, fetcher, analyzer=None, retrieval=None, events=None, agent=None,
    topics=None, briefings=None, scheduler=None, evaluation=None, stock_news=None,
    companies=None, akshare_feeds=None, research_board=None, simulated_evaluation=None,
    research_runs=None, disclosures=None, playbook_planner=None,
    recover_interrupted_on_startup=False,
) -> APIRouter:
    router = APIRouter(prefix="/api/finsight", tags=["finsight"])
    ingestion = FinSightIngestionService(store, fetcher)
    company_repository = companies or CompanyRepository(store)
    research_service = research_board or FinSightResearchBoardService(store, company_repository)
    stock_ingestion = stock_news or AkShareStockNewsService(
        store, companies=company_repository
    )
    akshare_ingestion = akshare_feeds or AkShareFeedService(
        store, companies=company_repository
    )
    company_service = FinSightCompanyService(company_repository, stock_ingestion)
    analysis = FinSightAnalysisService(store, analyzer) if analyzer is not None else None
    simulated_service = simulated_evaluation or (
        SimulatedEvaluationService(store, evaluation.repository, company_repository)
        if evaluation is not None else None
    )
    operation_lock = threading.Lock()
    disclosure_service = disclosures or CninfoDisclosureService(
        store, companies=company_repository
    )
    entity_aliases = {
        company.display_name: company.stock_code
        for company in company_repository.list(include_disabled=True)
    }
    for name, code in {
        "宁德时代": "300750", "贵州茅台": "600519", "中国平安": "601318", "比亚迪": "002594",
    }.items():
        entity_aliases.setdefault(name, code)
    planner = playbook_planner or ResearchPlaybookPlanner(
        rewriter=analyzer,
        entity_aliases=entity_aliases,
    )
    research_run_service = research_runs or ResearchRunService(
        store,
        company_repository,
        research_service,
        company_service.collect,
        disclosure_collector=disclosure_service.collect,
        planner=planner,
        entity_aliases=entity_aliases,
        channel_collector=akshare_ingestion.collect,
        channels=tuple(definition.source.feed_id for definition in AKSHARE_FEEDS if definition.supported),
        analysis_service=analysis,
    )
    if recover_interrupted_on_startup:
        router.add_event_handler("startup", research_run_service.recover_interrupted)
    research_project_service = ResearchProjectService(
        store,
        research_run_service,
        research_service,
        agent.repository if agent is not None else AgentRepository(store),
    )

    @contextmanager
    def exclusive_operation():
        if not operation_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="另一项采集或维护任务正在执行，请稍后重试")
        try:
            yield
        finally:
            operation_lock.release()

    def records():
        return store.list(limit=100000)

    @router.get("/sources", response_model=list[SourceConfig])
    def sources():
        return SOURCES

    @router.get("/sources/akshare")
    def akshare_sources():
        return [source_view(definition) for definition in AKSHARE_FEEDS]

    @router.post("/collections/akshare/{feed_id}", response_model=CollectionRun)
    def collect_akshare(feed_id: str, request: AkShareCollectionRequest):
        try:
            with exclusive_operation():
                return akshare_ingestion.collect(feed_id, request.limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="未配置的 AKShare 频道") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/collections/{feed_id}", response_model=CollectionRun)
    def collect(feed_id: str):
        try:
            with exclusive_operation():
                return ingestion.collect(feed_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="未配置的 feed") from exc

    @router.post("/stock-news/collections", response_model=CollectionRun)
    def collect_stock_news(request: StockNewsCollectionRequest):
        with exclusive_operation():
            return stock_ingestion.collect(request.stock_code, request.limit)

    @router.post("/disclosures/cninfo/collections", response_model=CollectionRun)
    def collect_cninfo_disclosures(request: DisclosureCollectionRequest):
        if company_repository.get(request.stock_code) is None:
            raise HTTPException(status_code=404, detail="关注企业不存在，请先发起研究或加入关注列表")
        with exclusive_operation():
            return disclosure_service.collect(
                request.stock_code,
                request.limit,
                request.start_date,
                request.end_date,
            )

    @router.get("/companies", response_model=list[CompanyWatchItem])
    def list_companies(include_disabled: bool = False):
        return company_repository.list(include_disabled=include_disabled)

    @router.put("/companies/{stock_code}", response_model=CompanyWatchItem)
    def register_company(
        request: CompanyWatchRequest,
        stock_code: str = Path(pattern=r"^\d{6}$"),
    ):
        return company_repository.register(
            stock_code, request.display_name, enabled=request.enabled
        )

    @router.delete("/companies/{stock_code}", response_model=CompanyWatchItem)
    def disable_company(stock_code: str = Path(pattern=r"^\d{6}$")):
        try:
            return company_repository.disable(stock_code)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="关注企业不存在") from exc

    @router.get("/companies/{stock_code}/news", response_model=CompanyNewsResponse)
    def company_news(
        stock_code: str = Path(pattern=r"^\d{6}$"),
        limit: int = Query(default=30, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        company = company_repository.get(stock_code)
        if company is None:
            raise HTTPException(status_code=404, detail="关注企业不存在")
        items = company_repository.news(stock_code, limit=limit, offset=offset)
        return CompanyNewsResponse(
            status="available" if items else "missing",
            company=company,
            items=items,
            total=company_repository.news_count(stock_code),
            limit=limit,
            offset=offset,
            limitations=[
                "企业关联来自关注代码、用户提供的名称或上游查询关系，不等于企业事实已核实。",
                "upstream_only 表示原文未直接命中代码或名称，Agent 不得把它当成该企业直接证据。",
            ],
        )

    @router.post("/companies/collections", response_model=CompanyCollectionBatch)
    def collect_companies(request: CompanyCollectionRequest):
        try:
            with exclusive_operation():
                return company_service.collect(request.stock_code, request.limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="关注企业不存在，请先加入关注列表") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/research/runs", response_model=ResearchRunResponse, status_code=202)
    def start_research_run(request: ResearchRunRequest):
        normalized = request.model_copy(update={
            "published_after": _utc(request.published_after),
            "published_before": _utc(request.published_before),
        })
        if not operation_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="另一项研究或维护任务正在执行，请稍后重试")
        try:
            return research_run_service.start(
                normalized, after_release=operation_lock.release
            )
        except KeyError as exc:
            operation_lock.release()
            raise HTTPException(status_code=404, detail="关注企业不存在") from exc
        except ValueError as exc:
            operation_lock.release()
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception:
            operation_lock.release()
            raise

    @router.get("/research/runs/{run_id}", response_model=ResearchRunResponse)
    def get_research_run(run_id: str = Path(pattern=r"^research_run:[0-9a-f]{32}$")):
        response = research_run_service.get(run_id)
        if response is None:
            raise HTTPException(status_code=404, detail="研究任务不存在")
        return response

    @router.get("/research/projects", response_model=list[ResearchProjectSummary])
    def list_research_projects(limit: int = Query(default=20, ge=1, le=100)):
        return research_project_service.list(limit=limit)

    @router.get("/research/projects/{run_id}", response_model=ResearchProjectResponse)
    def get_research_project(run_id: str = Path(pattern=r"^research_run:[0-9a-f]{32}$")):
        try:
            return research_project_service.get(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="研究项目不存在") from exc

    @router.post("/research/projects/{run_id}/artifact", response_model=ResearchArtifactResponse)
    def create_research_artifact(
        request: ResearchArtifactRequest,
        run_id: str = Path(pattern=r"^research_run:[0-9a-f]{32}$"),
    ):
        try:
            return research_project_service.create_artifact(run_id, title=request.title)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="研究项目不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/research/artifacts/{artifact_id}", response_model=ResearchArtifactResponse)
    def get_research_artifact(artifact_id: str):
        try:
            return research_project_service.get_artifact(artifact_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Artifact 不存在") from exc

    @router.get("/research/artifacts/{artifact_id}/export")
    def export_research_artifact(
        artifact_id: str,
        download: bool = False,
    ):
        try:
            artifact, content = research_project_service.export_artifact(artifact_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Artifact 不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        headers = {
            "Content-Security-Policy": (
                "default-src 'none'; style-src 'unsafe-inline'; img-src https:; "
                "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
            ),
            "X-Content-Type-Options": "nosniff",
        }
        if download:
            headers["Content-Disposition"] = f'attachment; filename="finsight-{artifact_id[-8:]}.html"'
        return HTMLResponse(content=content, headers=headers)

    @router.post("/research/artifacts/{artifact_id}/annotations", response_model=ResearchArtifactResponse)
    def annotate_research_artifact(
        request: ResearchAnnotationRequest,
        artifact_id: str,
    ):
        try:
            return research_project_service.annotate(artifact_id, request)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Artifact 不存在") from exc

    @router.post("/research/board", response_model=ResearchBoardResponse)
    def generate_research_board(request: ResearchBoardRequest):
        normalized = request.model_copy(update={
            "published_after": _utc(request.published_after),
            "published_before": _utc(request.published_before),
        })
        try:
            return research_service.generate(normalized)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="关注企业不存在") from exc

    @router.get("/research/boards", response_model=list[ResearchBoardSummary])
    def list_research_boards(
        stock_code: str = Query(pattern=r"^\d{6}$"),
        limit: int = Query(default=50, ge=2, le=100),
    ):
        try:
            return research_service.list(stock_code, limit=limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="关注企业不存在") from exc

    @router.post("/research/boards/compare", response_model=ResearchSnapshotDiffResponse)
    def compare_research_snapshots(request: ResearchSnapshotCompareRequest):
        try:
            return research_service.compare_snapshots(
                request.before_board_id, request.after_board_id
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="研究快照不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/research/boards/{board_id}", response_model=ResearchBoardResponse)
    def get_research_board(board_id: str = Path(pattern=r"^board:[0-9a-f]{32}$")):
        response = research_service.get(board_id)
        if response is None:
            raise HTTPException(status_code=404, detail="研究快照不存在")
        return response

    @router.post("/research/compare", response_model=ResearchCompareResponse)
    def compare_research_materials(request: ResearchCompareRequest):
        try:
            return research_service.compare(request.left_news_id, request.right_news_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="新闻不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/maintenance/refresh")
    def refresh_core_pipeline():
        with exclusive_operation():
            return run_maintenance(steps=CORE_STEPS)

    @router.get("/collections", response_model=list[CollectionRun])
    def collections(limit: int = Query(default=20, ge=1, le=100)):
        return store.list_runs(limit)

    @router.get("/scheduler/status", response_model=SchedulerStatus)
    def scheduler_status():
        if scheduler is None:
            raise HTTPException(status_code=503, detail="RSS 调度器未配置")
        return scheduler.status()

    @router.get("/companies/scheduler", response_model=SchedulerStatus)
    def company_scheduler_status():
        return scheduler_status()

    @router.post("/companies/scheduler", response_model=SchedulerStatus)
    def toggle_company_scheduler(request: SchedulerToggleRequest):
        if request.enabled:
            return start_scheduler()
        return stop_scheduler()

    @router.post("/scheduler/run", response_model=SchedulerRunResult)
    def run_scheduler():
        if scheduler is None:
            raise HTTPException(status_code=503, detail="RSS 调度器未配置")
        try:
            return scheduler.run_once(trigger="manual")
        except SchedulerBusyError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/scheduler/start", response_model=SchedulerStatus)
    def start_scheduler():
        if scheduler is None:
            raise HTTPException(status_code=503, detail="RSS 调度器未配置")
        try:
            return scheduler.start()
        except SchedulerDisabledError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

    @router.post("/scheduler/stop", response_model=SchedulerStatus)
    def stop_scheduler():
        if scheduler is None:
            raise HTTPException(status_code=503, detail="RSS 调度器未配置")
        return scheduler.stop()

    @router.get("/news", response_model=NewsListResponse)
    def news(
        q: str | None = Query(default=None, max_length=100),
        source_id: str | None = Query(default=None, max_length=40),
        published_after: datetime | None = None,
        published_before: datetime | None = None,
        processing_status: str | None = Query(default=None, pattern=r"^(collected|partial)$"),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        filters = {
            "q": q.strip() if q else None,
            "source_id": source_id,
            "published_after": _utc(published_after),
            "published_before": _utc(published_before),
            "processing_status": processing_status,
        }
        items = store.list(**filters, limit=limit, offset=offset)
        return NewsListResponse(
            status="available" if items else "missing",
            items=items,
            total=store.count(**filters),
            limit=limit,
            offset=offset,
            limitations=[
                "结果只来自已配置 feed 的已采集记录，不代表全网新闻。",
                "内容为来源 feed 必要内容或摘要，不能据此推断完整正文已覆盖。",
            ],
        )

    @router.post("/analysis/run", response_model=AnalysisRun)
    def run_analysis(request: AnalysisBatchRequest):
        if analysis is None:
            raise HTTPException(status_code=503, detail="FinCUGE Analyzer 未配置")
        try:
            with exclusive_operation():
                return analysis.run(
                    feed_id=request.feed_id,
                    limit=request.limit,
                    news_id=request.news_id,
                )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="feed 或新闻不存在") from exc

    @router.get("/analysis/runs", response_model=list[AnalysisRun])
    def analysis_runs(limit: int = Query(default=20, ge=1, le=100)):
        return store.list_analysis_runs(limit)

    @router.get("/analysis/stats", response_model=AnalysisStats)
    def analysis_stats():
        stats = store.analysis_stats()
        if evaluation is not None:
            limitations = [
                item for item in stats.limitations if "没有人工真值" not in item
            ]
            limitations.append("多任务人工指标以 /api/finsight/evaluation/metrics 为准，不在单一 macro_f1 字段混算。")
            stats = stats.model_copy(update={
                "evaluation_status": evaluation.metrics().evaluation_status,
                "macro_f1": None,
                "limitations": limitations,
            })
        return stats

    @router.post("/evaluation/samples", response_model=EvaluationSampleResponse)
    def create_evaluation_sample(request: EvaluationSampleRequest):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        return evaluation.create_sample(request)

    @router.get("/evaluation/samples/{sample_id}", response_model=EvaluationSampleResponse)
    def get_evaluation_sample(sample_id: str = Path(pattern=r"^eval:[0-9a-f]{24}$")):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        response = evaluation.get_sample(sample_id)
        if response is None:
            raise HTTPException(status_code=404, detail="盲审样本不存在")
        return response

    @router.get("/evaluation/queue", response_model=EvaluationQueueResponse)
    def evaluation_queue(
        feed_id: str | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        if feed_id and not known_feed_id(feed_id):
            raise HTTPException(status_code=404, detail="未配置的 feed")
        return evaluation.queue(feed_id=feed_id, limit=limit, offset=offset)

    @router.post("/evaluation/review", response_model=EvaluationReviewResponse)
    def review_evaluation(request: EvaluationReviewRequest):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        try:
            return evaluation.review(request)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="新闻不存在") from exc
        except EvaluationError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/evaluation/metrics", response_model=EvaluationReport)
    def evaluation_metrics():
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        return evaluation.metrics()

    @router.post("/evaluation/simulated/run", response_model=SimulatedEvaluationReport)
    def run_simulated_evaluation(request: SimulatedReviewRunRequest):
        if simulated_service is None:
            raise HTTPException(status_code=503, detail="模拟评审服务未配置")
        try:
            return simulated_service.run(
                news_id=request.news_id, limit=request.limit, strategy=request.strategy
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="新闻不存在") from exc

    @router.get("/evaluation/simulated/report", response_model=SimulatedEvaluationReport)
    def simulated_evaluation_report():
        if simulated_service is None:
            raise HTTPException(status_code=503, detail="模拟评审服务未配置")
        return simulated_service.report()

    @router.get("/evaluation/history/{news_id}", response_model=EvaluationHistoryResponse)
    def evaluation_history(news_id: str):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        try:
            items = evaluation.history(news_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="新闻不存在") from exc
        return EvaluationHistoryResponse(
            items=items,
            total=len(items),
            limitations=["每次修订均保留，最新记录是当前评审；历史评审不代表当前正文仍有效。"],
        )

    @router.get("/retrieval/status", response_model=RetrievalStatus)
    def retrieval_status():
        if retrieval is None:
            raise HTTPException(status_code=503, detail="BGE Retrieval 未配置")
        return retrieval.status(records())

    @router.post("/retrieval/rebuild", response_model=RetrievalStatus)
    def rebuild_retrieval():
        if retrieval is None:
            raise HTTPException(status_code=503, detail="BGE Retrieval 未配置")
        try:
            with exclusive_operation():
                retrieval.build(records())
                return retrieval.status(records())
        except RetrievalError as exc:
            raise HTTPException(status_code=503, detail=f"索引重建失败：{exc}") from exc

    @router.get("/retrieval/search", response_model=RetrievalResponse)
    def retrieval_search(
        q: str = Query(min_length=1, max_length=1000),
        top_k: int = Query(default=5, ge=1, le=20),
        feed_id: str | None = None,
        source_id: str | None = None,
        published_after: datetime | None = None,
        published_before: datetime | None = None,
    ):
        if retrieval is None:
            raise HTTPException(status_code=503, detail="BGE Retrieval 未配置")
        if feed_id and not known_feed_id(feed_id):
            raise HTTPException(status_code=404, detail="未配置的 feed")
        try:
            return retrieval.search(
                records(),
                query=q,
                top_k=top_k,
                feed_id=feed_id,
                source_id=source_id,
                published_after=_utc(published_after),
                published_before=_utc(published_before),
            )
        except RetrievalError as exc:
            status_code = 409 if exc.code == "index_stale" else 503
            if exc.code in {"invalid_query", "invalid_top_k"}:
                status_code = 422
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @router.post("/topics/build", response_model=TopicBuildRun)
    def build_topics():
        if topics is None:
            raise HTTPException(status_code=503, detail="主题服务未配置")
        return topics.build(records())

    @router.get("/topics", response_model=list[TopicSummary])
    def topic_list(q: str | None = Query(default=None, max_length=100)):
        if topics is None:
            raise HTTPException(status_code=503, detail="主题服务未配置")
        return topics.list(q)

    @router.get("/topics/runs", response_model=list[TopicBuildRun])
    def topic_runs(limit: int = Query(default=20, ge=1, le=100)):
        if topics is None:
            raise HTTPException(status_code=503, detail="主题服务未配置")
        return topics.repository.list_runs(limit)

    @router.get("/topics/{topic_id}", response_model=TopicDetail)
    def topic_detail(topic_id: str):
        if topics is None:
            raise HTTPException(status_code=503, detail="主题服务未配置")
        try:
            return topics.detail(topic_id)
        except TopicError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/topics/{topic_id}/trend", response_model=list[TopicTrendPoint])
    def topic_trend(
        topic_id: str,
        start_at: datetime | None = None,
        end_at: datetime | None = None,
    ):
        if topics is None:
            raise HTTPException(status_code=503, detail="主题服务未配置")
        if topic_id not in TOPIC_BY_ID:
            raise HTTPException(status_code=404, detail="主题不存在")
        return topics.trend(topic_id, _utc(start_at), _utc(end_at))

    @router.post("/events/candidates/detect", response_model=CandidateRun)
    def detect_events():
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        try:
            return events.detect(records())
        except EventError as exc:
            status_code = 409 if exc.code == "index_stale" else 503
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @router.get("/events/candidates", response_model=list[EventCandidate])
    def event_candidates(
        status: str | None = Query(default=None, pattern=r"^(candidate|needs_review|confirmed|rejected)$"),
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        return events.repository.list_candidates(status=status, limit=limit, offset=offset)

    @router.get("/events/candidate-runs", response_model=list[CandidateRun])
    def event_candidate_runs(limit: int = Query(default=20, ge=1, le=100)):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        return events.repository.list_runs(limit)

    @router.get("/events/candidates/{candidate_id}", response_model=EventCandidate)
    def event_candidate_detail(candidate_id: str):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        candidate = events.repository.get_candidate(candidate_id)
        if candidate is None:
            raise HTTPException(status_code=404, detail="候选不存在")
        return candidate

    @router.post("/events/review", response_model=EventReviewResponse)
    def review_event(request: EventReviewRequest):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        try:
            detail = events.review(
                candidate_id=request.candidate_id,
                action=request.action,
                event_title=request.event_title,
                event_type=request.event_type,
                reviewer=request.reviewer,
                verification_notes=request.verification_notes,
            )
            return EventReviewResponse(
                status="confirmed" if request.action == "confirm" else "rejected",
                candidate_id=request.candidate_id,
                event_id=detail.event.event_id if detail else None,
                detail=detail,
                limitations=[
                    "确认或拒绝只记录复核决定，不证明事件事实已独立验证。",
                    "候选和事件关联不得解释为股价预测或投资建议。",
                ],
            )
        except EventError as exc:
            if exc.code in {"not_found", "material_not_found"}:
                status_code = 404
            elif exc.code == "invalid_title":
                status_code = 422
            elif exc.code in {"already_confirmed", "already_rejected", "event_membership_conflict"}:
                status_code = 409
            else:
                status_code = 503
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @router.get("/events", response_model=list[EventDetail])
    def event_list(limit: int = Query(default=20, ge=1, le=100)):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        return events.repository.list_events(limit)

    @router.get("/events/evaluation", response_model=EventEvaluationReport)
    def event_evaluation():
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        return events.evaluation()

    @router.get("/events/{event_id}", response_model=EventDetail)
    def event_detail(event_id: str):
        if events is None:
            raise HTTPException(status_code=503, detail="事件候选服务未配置")
        detail = events.repository.get_event(event_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="事件不存在")
        return detail

    @router.get("/news/{news_id}/analysis", response_model=NewsAnalysisResponse)
    def news_analysis(news_id: str):
        result = store.analysis_for_news(news_id)
        if result is None:
            raise HTTPException(status_code=404, detail="新闻不存在")
        return result

    @router.get("/news/{news_id}", response_model=NewsItem)
    def news_detail(news_id: str):
        record = store.get(news_id)
        if record is None:
            raise HTTPException(status_code=404, detail="新闻不存在")
        return record

    @router.get("/stats", response_model=FinSightStats)
    def stats():
        return store.stats()

    @router.post("/briefings/generate", response_model=Briefing)
    def generate_briefing(request: BriefingRequest):
        if briefings is None:
            raise HTTPException(status_code=503, detail="简报服务未配置")
        date = request.date or datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        return briefings.generate(date, request.top_k)

    @router.get("/briefings", response_model=list[Briefing])
    def briefing_list(limit: int = Query(default=20, ge=1, le=100)):
        if briefings is None:
            raise HTTPException(status_code=503, detail="简报服务未配置")
        return briefings.repository.list(limit)

    @router.get("/briefings/{briefing_id}", response_model=Briefing)
    def briefing_detail(briefing_id: str):
        if briefings is None:
            raise HTTPException(status_code=503, detail="简报服务未配置")
        briefing = briefings.repository.get(briefing_id)
        if briefing is None:
            raise HTTPException(status_code=404, detail="简报不存在")
        return briefing

    @router.post("/agent/chat", response_model=AgentResponse)
    def agent_chat(request: AgentAskRequest):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        if request.research_run_id and research_run_service.get(request.research_run_id) is None:
            raise HTTPException(status_code=404, detail="关联研究任务不存在")
        return agent.run(request)

    @router.get("/agent/sessions", response_model=list[AgentResponse])
    def agent_sessions(limit: int = Query(default=20, ge=1, le=100)):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        return agent.repository.list(limit)

    @router.get("/agent/conversations/{conversation_id}", response_model=list[AgentResponse])
    def agent_conversation(
        conversation_id: str = Path(pattern=r"^conv:[0-9a-f]{32}$"),
        limit: int = Query(default=50, ge=1, le=100),
    ):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        return agent.repository.history(conversation_id, limit=limit)

    @router.get("/agent/sessions/{session_id}", response_model=AgentResponse)
    def agent_session(session_id: str):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        response = agent.repository.get(session_id)
        if response is None:
            raise HTTPException(status_code=404, detail="Agent 会话不存在或尚未完成")
        return response

    @router.get("/agent/sessions/{session_id}/tools", response_model=list[AgentToolTrace])
    def agent_session_tools(session_id: str):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        if agent.repository.get(session_id) is None:
            raise HTTPException(status_code=404, detail="Agent 会话不存在")
        return agent.repository.tool_logs(session_id)

    return router

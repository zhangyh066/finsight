from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query

from app.finsight.agent import FinSightAgent
from app.finsight.analysis import FinSightAnalysisService
from app.finsight.event_store import EventError
from app.finsight.evaluation_service import EvaluationError
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.models import (
    AgentAskRequest,
    AgentResponse,
    AgentToolTrace,
    Briefing,
    BriefingRequest,
    AnalysisBatchRequest,
    AnalysisRun,
    AnalysisStats,
    CandidateRun,
    CollectionRun,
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
    FinSightStats,
    NewsAnalysisResponse,
    NewsItem,
    NewsListResponse,
    RetrievalResponse,
    RetrievalStatus,
    SchedulerRunResult,
    SchedulerStatus,
    SourceConfig,
    TopicBuildRun,
    TopicDetail,
    TopicSummary,
    TopicTrendPoint,
)
from app.finsight.retrieval import RetrievalError
from app.finsight.scheduler import SchedulerBusyError, SchedulerDisabledError
from app.finsight.topic_definitions import TOPIC_BY_ID
from app.finsight.topics import TopicError
from app.finsight.sources import SOURCES, get_source


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise HTTPException(status_code=422, detail="时间过滤参数必须包含时区")
    return value.astimezone(timezone.utc)


def create_finsight_router(
    store, fetcher, analyzer=None, retrieval=None, events=None, agent=None,
    topics=None, briefings=None, scheduler=None, evaluation=None,
) -> APIRouter:
    router = APIRouter(prefix="/api/finsight", tags=["finsight"])
    ingestion = FinSightIngestionService(store, fetcher)
    analysis = FinSightAnalysisService(store, analyzer) if analyzer is not None else None

    def records():
        return store.list(limit=100000)

    @router.get("/sources", response_model=list[SourceConfig])
    def sources():
        return SOURCES

    @router.post("/collections/{feed_id}", response_model=CollectionRun)
    def collect(feed_id: str):
        try:
            return ingestion.collect(feed_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="未配置的 feed") from exc

    @router.get("/collections", response_model=list[CollectionRun])
    def collections(limit: int = Query(default=20, ge=1, le=100)):
        return store.list_runs(limit)

    @router.get("/scheduler/status", response_model=SchedulerStatus)
    def scheduler_status():
        if scheduler is None:
            raise HTTPException(status_code=503, detail="RSS 调度器未配置")
        return scheduler.status()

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

    @router.get("/evaluation/queue", response_model=EvaluationQueueResponse)
    def evaluation_queue(
        feed_id: str | None = None,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ):
        if evaluation is None:
            raise HTTPException(status_code=503, detail="人工评估服务未配置")
        if feed_id and get_source(feed_id) is None:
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
        if feed_id and get_source(feed_id) is None:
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
        return agent.run(request)

    @router.get("/agent/sessions", response_model=list[AgentResponse])
    def agent_sessions(limit: int = Query(default=20, ge=1, le=100)):
        if agent is None:
            raise HTTPException(status_code=503, detail="FinSight Agent 未配置")
        return agent.repository.list(limit)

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

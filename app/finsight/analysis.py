from uuid import uuid4

from app.adapters.errors import AdapterError
from app.finsight.models import AnalysisResult, AnalysisRun, NewsItem
from app.finsight.sources import get_source, known_feed_id
from app.schemas import utc_now


class AnalysisTaskFailure(RuntimeError):
    def __init__(self, task: str, code: str, message: str, success=0, skipped=0):
        super().__init__(message)
        self.task = task
        self.code = code
        self.success = success
        self.skipped = skipped


class FinSightAnalysisService:
    TASKS = ("emotion", "newscat", "entity")

    def __init__(self, store, analyzer):
        self.store = store
        self.analyzer = analyzer

    def _error_result(self, record: NewsItem, task: str, error: AdapterError) -> AnalysisResult:
        return AnalysisResult(
            analysis_id=uuid4().hex,
            news_id=record.news_id,
            task=task,
            status="error",
            request_id=f"local:{uuid4().hex}",
            raw_response={
                "source": error.source,
                "code": error.code,
                "message": error.message,
            },
            input_hash=record.content_hash,
            retrieved_at=utc_now(),
        )

    def _analyze_record(self, record: NewsItem) -> tuple[int, int]:
        if not record.content or not record.content_hash:
            raise ValueError("只有元数据的新闻不能执行正文分析")
        completed = self.store.completed_tasks(record.news_id, record.content_hash)
        success = 0
        skipped = 0
        for task in self.TASKS:
            if task in completed:
                skipped += 1
                continue
            try:
                raw = self.analyzer.infer(task, record.content, event_type="无")
                if not raw.get("request_id"):
                    raise AdapterError("FinCUGE", "invalid_response", "模型响应缺少 request_id")
                if raw.get("decision") not in {"auto", "hint", "abstain"}:
                    raise AdapterError("FinCUGE", "invalid_response", "模型响应缺少有效 decision")
                if not isinstance(raw.get("answer"), str) or not raw.get("answer", "").strip():
                    raise AdapterError("FinCUGE", "invalid_response", "模型响应缺少有效答案")
                result = AnalysisResult(
                    analysis_id=uuid4().hex,
                    news_id=record.news_id,
                    task=task,
                    status="completed",
                    answer=raw.get("answer"),
                    confidence=raw.get("confidence"),
                    decision=raw.get("decision"),
                    decision_reason=raw.get("decision_reason"),
                    schema_valid=raw.get("schema_valid"),
                    request_id=raw["request_id"],
                    adapter_version=raw.get("adapter_version"),
                    prompt_version=raw.get("prompt_version"),
                    flags=raw.get("flags", []),
                    probs=raw.get("probs"),
                    wall_ms=raw.get("wall_ms", raw.get("latency_ms")),
                    raw_response=raw,
                    input_hash=record.content_hash,
                    retrieved_at=utc_now(),
                )
                self.store.save_analysis(result)
                success += 1
            except AdapterError as exc:
                self.store.save_analysis(self._error_result(record, task, exc))
                raise AnalysisTaskFailure(
                    task, exc.code, exc.message, success=success, skipped=skipped
                ) from exc
            except (TypeError, ValueError) as exc:
                error = AdapterError(
                    "FinCUGE", "invalid_response", f"模型响应字段校验失败：{type(exc).__name__}"
                )
                self.store.save_analysis(self._error_result(record, task, error))
                raise AnalysisTaskFailure(
                    task, error.code, error.message, success=success, skipped=skipped
                ) from exc
        return success, skipped

    def run(self, feed_id: str | None = None, limit: int = 10, news_id: str | None = None) -> AnalysisRun:
        if feed_id and not known_feed_id(feed_id):
            raise KeyError(feed_id)
        if news_id:
            record = self.store.get(news_id)
            if record is None:
                raise KeyError(news_id)
            records = [record]
        else:
            records = self.store.list_pending(feed_id, limit)
        run = AnalysisRun(
            run_id=uuid4().hex,
            feed_id=feed_id,
            started_at=utc_now(),
            status="running",
            requested_count=len(records),
            pending_news_count=len(records),
            limitations=["FinCUGE 只描述输入文本，不生成财务事实、市场预测或人工准确率。"],
        )
        self.store.start_analysis_run(run)
        if not records:
            return self.store.finish_analysis_run(run.model_copy(update={
                "finished_at": utc_now(),
                "status": "available",
                "pending_news_count": 0,
                "limitations": [*run.limitations, "当前筛选范围没有待分析新闻，未调用模型。"],
            }))
        task_success = 0
        task_errors = 0
        skipped = 0
        processed = 0
        completed_news = 0
        partial_news = 0
        errors = []
        for record in records:
            processed += 1
            try:
                success, existing = self._analyze_record(record)
                task_success += success
                skipped += existing
            except AnalysisTaskFailure as exc:
                task_success += exc.success
                skipped += exc.skipped
                task_errors += 1
                errors.append(f"{record.news_id}/{exc.task}: {exc.code}: {exc}")
                break
            except Exception as exc:
                errors.append(f"{record.news_id}: {type(exc).__name__}: {exc}")
                break
            if len(self.store.completed_tasks(record.news_id, record.content_hash)) == 3:
                completed_news += 1
            else:
                partial_news += 1
        limitations = [*run.limitations]
        if processed < len(records):
            limitations.append("模型或存储失败后批次已停止，未处理记录保持待分析，可恢复后续跑。")
        if errors:
            status = "partial" if task_success or skipped or completed_news else "error"
        elif completed_news == len(records):
            status = "available"
        else:
            status = "partial"
        return self.store.finish_analysis_run(run.model_copy(update={
            "finished_at": utc_now(),
            "status": status,
            "processed_count": processed,
            "completed_news_count": completed_news,
            "partial_news_count": partial_news,
            "pending_news_count": len(records) - processed,
            "task_success_count": task_success,
            "task_error_count": task_errors,
            "skipped_existing_count": skipped,
            "errors": errors,
            "limitations": limitations,
        }))


def run_all_pending(service: FinSightAnalysisService, feed_id=None, chunk_size=20, max_batches=50):
    runs = []
    stopped_early = False
    for _ in range(max_batches):
        run = service.run(feed_id=feed_id, limit=chunk_size)
        runs.append(run)
        if run.status != "available":
            stopped_early = True
            break
        if run.requested_count == 0:
            break
    else:
        stopped_early = True
    return runs, stopped_early

import logging
import threading
from datetime import timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from app.finsight.ingestion import FinSightIngestionService
from app.finsight.models import SchedulerRunResult, SchedulerStatus
from app.finsight.scheduler_store import SchedulerRepository
from app.finsight.sources import SOURCES
from app.schemas import utc_now


LOGGER = logging.getLogger(__name__)
JOB_ID = "finsight-rss-collection"
SCHEDULER_TIMEZONE = "Asia/Shanghai"


class SchedulerDisabledError(RuntimeError):
    pass


class SchedulerBusyError(RuntimeError):
    pass


class FinSightScheduler:
    def __init__(
        self,
        ingestion: FinSightIngestionService,
        repository: SchedulerRepository,
        enabled: bool = False,
        interval_minutes: int = 60,
        sources=None,
        collectors=None,
        clock=utc_now,
    ):
        if not 5 <= interval_minutes <= 1440:
            raise ValueError("采集间隔必须为 5–1440 分钟")
        self.ingestion = ingestion
        self.repository = repository
        self.enabled = enabled
        self.interval_minutes = interval_minutes
        self.sources = tuple(source for source in (SOURCES if sources is None else sources) if source.enabled)
        self.collectors = dict(collectors or {})
        self.clock = clock
        self._run_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._scheduler: BackgroundScheduler | None = None

    def status(self) -> SchedulerStatus:
        with self._lifecycle_lock:
            scheduler = self._scheduler
            running = scheduler is not None and scheduler.running
            job = scheduler.get_job(JOB_ID) if running else None
            next_run_at = job.next_run_time if job else None
        run_count, last_run = self.repository.snapshot()
        active = self._run_lock.locked()
        limitations = [
            "仅顺序采集已启用的 RSS、AKShare 和关注企业来源，不自动执行 FinCUGE、索引迁移或事件确认。",
            "新记录需要显式重建新闻索引、迁移 pgvector 并更新主题后才会进入检索。",
            "单进程调度不支持多个 API worker 同时运行；状态只保留最近批次摘要和累计执行次数。",
            "调度停止不取消已开始的手动采集；已启动的来源请求完成后才释放批次锁。",
        ]
        if last_run and last_run.status == "running" and not active:
            limitations.append("上次批次停在 running 状态，可能被进程中断，不能视为成功，可手动重试。")
        return SchedulerStatus(
            enabled=self.enabled,
            storage_backend=getattr(self.repository, "backend", "sqlite"),
            running=running,
            run_in_progress=active,
            interval_minutes=self.interval_minutes,
            timezone=SCHEDULER_TIMEZONE,
            feed_ids=[*[source.feed_id for source in self.sources], *self.collectors],
            next_run_at=next_run_at,
            last_run_id=last_run.run_id if last_run else None,
            last_trigger=last_run.trigger if last_run else None,
            last_started_at=last_run.started_at if last_run else None,
            last_finished_at=last_run.finished_at if last_run else None,
            last_status=last_run.status if last_run else None,
            last_error="；".join(last_run.errors) if last_run and last_run.errors else None,
            run_count=run_count,
            duration_ms=last_run.duration_ms if last_run else None,
            limitations=limitations,
        )

    def start(self) -> SchedulerStatus:
        with self._lifecycle_lock:
            if not self.enabled:
                raise SchedulerDisabledError("定时采集未启用；请设置 FIP_FINSIGHT_SCHEDULE_ENABLED=true 后重启")
            if self._scheduler is not None and self._scheduler.running:
                return self.status()
            scheduler = BackgroundScheduler(timezone=ZoneInfo(SCHEDULER_TIMEZONE))
            scheduler.add_job(
                self.run_once,
                trigger="interval",
                minutes=self.interval_minutes,
                kwargs={"trigger": "scheduled"},
                id=JOB_ID,
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=300,
                next_run_time=self.clock() + timedelta(minutes=self.interval_minutes),
            )
            try:
                scheduler.start()
            except Exception:
                if scheduler.running:
                    scheduler.shutdown(wait=False)
                raise
            self._scheduler = scheduler
            return self.status()

    def stop(self) -> SchedulerStatus:
        with self._lifecycle_lock:
            scheduler = self._scheduler
            self._scheduler = None
            if scheduler is not None and scheduler.running:
                scheduler.shutdown(wait=True)
            return self.status()

    def run_once(self, trigger: Literal["manual", "scheduled"] = "manual") -> SchedulerRunResult | None:
        if not self._run_lock.acquire(blocking=False):
            if trigger == "scheduled":
                LOGGER.info("跳过 RSS 定时批次：上一批次仍在运行")
                return None
            raise SchedulerBusyError("已有 RSS 采集批次正在执行")
        started_at = self.clock()
        batch = SchedulerRunResult(
            run_id=f"schedule:{started_at.strftime('%Y%m%d%H%M%S%f')}",
            trigger=trigger,
            started_at=started_at,
            status="running",
            feed_count=len(self.sources) + len(self.collectors),
            limitations=["仅保存各 feed 允许保存的必要内容或摘要；来源明细见 collections。"],
        )
        try:
            self.repository.begin(batch)
        except Exception:
            self._run_lock.release()
            raise
        collections = []
        errors = []
        try:
            if not self.sources and not self.collectors:
                errors.append("没有已启用的采集来源")
            for source in self.sources:
                try:
                    run = self.ingestion.collect(source.feed_id)
                except Exception as exc:
                    LOGGER.exception("RSS 来源 %s 采集异常", source.feed_id)
                    errors.append(f"{source.feed_id}: {type(exc).__name__}: {exc}")
                    continue
                collections.append(run)
                errors.extend(f"{run.feed_id}: {error}" for error in run.errors)
            for feed_id, collector in self.collectors.items():
                try:
                    run = collector()
                except Exception as exc:
                    LOGGER.exception("扩展来源 %s 采集异常", feed_id)
                    errors.append(f"{feed_id}: {type(exc).__name__}: {exc}")
                    continue
                collections.append(run)
                errors.extend(f"{feed_id}: {error}" for error in run.errors)
            if not collections or all(run.status == "error" for run in collections):
                status = "error"
            elif errors or any(run.status != "available" for run in collections):
                status = "partial"
            else:
                status = "available"
        except Exception as exc:
            LOGGER.exception("RSS 调度批次异常")
            status = "error"
            errors.append(f"调度批次异常：{type(exc).__name__}: {exc}")
        finished_at = self.clock()
        result = batch.model_copy(update={
            "finished_at": finished_at,
            "status": status,
            "collections": collections,
            "collection_count": len(collections),
            "inserted_count": sum(run.inserted_count for run in collections),
            "updated_count": sum(run.updated_count for run in collections),
            "unchanged_count": sum(run.unchanged_count for run in collections),
            "error_count": len(errors),
            "errors": errors,
            "duration_ms": max(0, round((finished_at - started_at).total_seconds() * 1000)),
        })
        try:
            return self.repository.finish(result)
        finally:
            self._run_lock.release()

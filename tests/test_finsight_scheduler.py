import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.fetcher import FeedFetchError, FetchResult
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.models import SchedulerRunResult
from app.finsight.router import create_finsight_router
from app.finsight.scheduler import (
    JOB_ID,
    FinSightScheduler,
    SchedulerBusyError,
)
from app.finsight.scheduler_store import SchedulerRepository
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


def feed(source):
    host = sorted(source.allowed_item_hosts)[0]
    url = f"https://{host}/{source.feed_id}/item-1"
    return f"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>
    <item><title>{source.feed_id} 测试标题</title><link>{url}</link>
    <guid>{source.feed_id}-item-1</guid><pubDate>2026-11-24 09:30:00</pubDate>
    <description><![CDATA[{source.feed_id} 测试正文]]></description></item>
    </channel></rss>""".encode()


class StaticFetcher:
    def __init__(self, failing_feeds=()):
        self.failing_feeds = set(failing_feeds)
        self.calls = []

    def fetch(self, source):
        self.calls.append(source.feed_id)
        if source.feed_id in self.failing_feeds:
            raise FeedFetchError("network down")
        return FetchResult(content=feed(source), http_status=200)


class BlockingFetcher(StaticFetcher):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def fetch(self, source):
        self.entered.set()
        assert self.release.wait(timeout=5)
        return super().fetch(source)


def make_scheduler(tmp_path, fetcher=None, enabled=False, interval=60, sources=None):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    fetcher = fetcher or StaticFetcher()
    scheduler = FinSightScheduler(
        FinSightIngestionService(store, fetcher),
        SchedulerRepository(tmp_path / "finsight.db"),
        enabled=enabled,
        interval_minutes=interval,
        sources=SOURCES if sources is None else sources,
    )
    return scheduler, store, fetcher


def test_manual_collection_when_disabled_is_idempotent_and_persistent(tmp_path):
    scheduler, store, fetcher = make_scheduler(tmp_path)
    first = scheduler.run_once()
    assert first.status == "available"
    assert first.trigger == "manual"
    assert first.collection_count == 3
    assert first.inserted_count == 3
    assert store.stats().news_total == 3

    second = scheduler.run_once()
    assert second.status == "available"
    assert second.inserted_count == 0
    assert second.unchanged_count == 3
    assert store.stats().news_total == 3
    assert fetcher.calls == [source.feed_id for source in SOURCES] * 2
    status = scheduler.status()
    assert status.enabled is False
    assert status.storage_backend == "sqlite"
    assert status.running is False
    assert status.run_count == 2
    assert status.last_status == "available"
    assert status.last_finished_at == second.finished_at
    assert status.duration_ms == second.duration_ms


def test_disabled_start_returns_403_but_manual_api_run_is_allowed(tmp_path):
    scheduler, store, _ = make_scheduler(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(
        store, StaticFetcher(), scheduler=scheduler,
    ))
    client = TestClient(app)
    assert client.get("/api/finsight/scheduler/status").json()["enabled"] is False
    assert client.post("/api/finsight/scheduler/start").status_code == 403
    response = client.post("/api/finsight/scheduler/run")
    assert response.status_code == 200
    assert response.json()["inserted_count"] == 3
    assert len(response.json()["collections"]) == 3
    assert client.post("/api/finsight/scheduler/stop").json()["running"] is False


def test_enabled_start_is_idempotent_and_has_delayed_next_run(tmp_path):
    scheduler, _, _ = make_scheduler(tmp_path, enabled=True)
    before = datetime.now(timezone.utc)
    first = scheduler.start()
    second = scheduler.start()
    assert first.running is True
    assert second.next_run_at == first.next_run_at
    assert first.next_run_at > before + timedelta(minutes=59)
    assert first.interval_minutes == 60
    assert first.run_count == 0
    stopped = scheduler.stop()
    assert stopped.running is False
    assert stopped.next_run_at is None
    assert scheduler.stop().running is False


def test_apscheduler_executes_job_and_stops_without_live_thread(tmp_path):
    scheduler, store, _ = make_scheduler(tmp_path, enabled=True, interval=5, sources=[SOURCES[0]])
    scheduler.start()
    background = scheduler._scheduler
    background.get_job(JOB_ID).modify(next_run_time=datetime.now(timezone.utc))
    deadline = time.monotonic() + 10
    while scheduler.status().run_count == 0 and time.monotonic() < deadline:
        time.sleep(0.02)
    for _ in range(100):
        if not scheduler.status().run_in_progress:
            break
        time.sleep(0.02)
    status = scheduler.stop()
    assert status.run_count == 1
    assert status.last_trigger == "scheduled"
    assert status.last_status == "available"
    assert store.stats().news_total == 1
    assert background._thread is None or not background._thread.is_alive()


def test_concurrent_manual_and_scheduled_runs_do_not_overlap(tmp_path):
    fetcher = BlockingFetcher()
    scheduler, store, _ = make_scheduler(tmp_path, fetcher=fetcher, sources=[SOURCES[0]])
    results = []
    worker = threading.Thread(target=lambda: results.append(scheduler.run_once()))
    worker.start()
    assert fetcher.entered.wait(timeout=5)
    with pytest.raises(SchedulerBusyError, match="仍在执行|正在执行"):
        scheduler.run_once()
    assert scheduler.run_once(trigger="scheduled") is None
    assert scheduler.status().run_in_progress is True
    fetcher.release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert results[0].status == "available"
    assert scheduler.status().run_count == 1
    assert store.stats().news_total == 1
    assert len(store.list_runs()) == 1


def test_source_failure_is_partial_and_persisted_not_success(tmp_path):
    scheduler, store, _ = make_scheduler(
        tmp_path, fetcher=StaticFetcher(failing_feeds={"stats_zxfb"}),
    )
    result = scheduler.run_once()
    assert result.status == "partial"
    assert result.collection_count == 3
    assert result.inserted_count == 2
    assert result.error_count == 1
    assert result.errors == ["stats_zxfb: network down"]
    status = scheduler.status()
    assert status.last_status == "partial"
    assert status.last_error == "stats_zxfb: network down"
    assert status.run_count == 1
    assert store.stats().news_total == 2


def test_all_failed_sources_produce_error_batch(tmp_path):
    scheduler, store, _ = make_scheduler(
        tmp_path, fetcher=StaticFetcher(failing_feeds={source.feed_id for source in SOURCES}),
    )
    result = scheduler.run_once()
    assert result.status == "error"
    assert result.inserted_count == 0
    assert result.error_count == 3
    assert store.stats().news_total == 0
    assert scheduler.status().last_status == "error"


@pytest.mark.parametrize("minutes", [-1, 0, 4, 1441])
def test_invalid_interval_is_rejected(tmp_path, minutes):
    with pytest.raises(ValueError, match="5–1440"):
        make_scheduler(tmp_path, interval=minutes)


def test_interrupted_running_state_is_not_reported_as_success(tmp_path):
    repository = SchedulerRepository(tmp_path / "finsight.db")
    repository.begin(SchedulerRunResult(
        run_id="schedule:interrupted",
        trigger="scheduled",
        started_at=NOW,
        status="running",
    ))
    scheduler, _, _ = make_scheduler(tmp_path)
    status = scheduler.status()
    assert status.last_status == "running"
    assert status.run_in_progress is False
    assert any("不能视为成功" in item for item in status.limitations)

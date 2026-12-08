import subprocess
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.akshare_feeds import (
    AKSHARE_FEEDS,
    FEED_BY_ID,
    AkShareFeedClient,
    AkShareFeedError,
    AkShareFeedService,
    parse_akshare_feed_item,
    source_view,
)
from app.finsight.models import SchedulerRunResult
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.router import create_finsight_router
from app.finsight.scheduler import FinSightScheduler
from app.finsight.scheduler_store import SchedulerRepository
from app.finsight.stock_news import StockNewsFetchResult
from app.finsight.store import SQLiteFinSightStore
from app.finsight.sources import SOURCES


NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
EM = FEED_BY_ID["akshare_global_em"]


def row(**changes):
    values = {
        "标题": "微软呼吁 AI 安全立法",
        "摘要": "微软在公司官网发文，呼吁通过人工智能安全立法。",
        "发布时间": "2026-12-08 20:16:04",
        "链接": "https://finance.eastmoney.com/a/202612083950263082.html",
    }
    values.update(changes)
    return values


class FakeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def fetch(self, feed_id, limit):
        self.calls.append((feed_id, limit))
        if self.error:
            raise self.error
        return self.result


def test_only_sources_with_per_article_links_are_enabled():
    supported = [item.source.feed_id for item in AKSHARE_FEEDS if item.supported]
    assert supported == ["akshare_global_em", "akshare_global_futu", "akshare_global_ths"]
    for feed_id in ["akshare_global_cls", "akshare_global_sina"]:
        view = source_view(FEED_BY_ID[feed_id])
        assert view["supported"] is False
        assert "链接" in view["limitations"][0]


def test_parser_preserves_real_source_content_time_and_url():
    record = parse_akshare_feed_item(row(), EM, NOW)
    assert record.publisher == "东方财富"
    assert record.source_id == "akshare_global_em"
    assert record.title == "微软呼吁 AI 安全立法"
    assert record.published_at == datetime(2026, 12, 8, 12, 16, 4, tzinfo=timezone.utc)
    assert record.content_scope == "excerpt"
    assert record.collected_at == NOW
    assert record.content_hash


def test_missing_article_url_is_not_replaced_by_channel_page():
    with pytest.raises(ValueError, match="未使用频道页代替"):
        parse_akshare_feed_item(row(链接=""), EM, NOW)


def test_collection_is_idempotent_and_limit_is_not_failure(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_akshare_feed_item(row(), EM, NOW)
    client = FakeClient(StockNewsFetchResult([record], [], 2, not_collected_count=1))
    service = AkShareFeedService(store, client)
    first = service.collect("akshare_global_em", limit=1)
    second = service.collect("akshare_global_em", limit=1)
    assert first.status == second.status == "available"
    assert first.inserted_count == 1
    assert second.unchanged_count == 1
    assert first.skipped_count == 1
    assert first.error_count == 0
    assert store.stats().news_total == 1


def test_unsupported_source_is_explicit_and_creates_no_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    service = AkShareFeedService(store, FakeClient())
    result = service.collect("akshare_global_cls")
    assert result.status == "error"
    assert "没有逐篇原文链接" in result.errors[0]
    assert store.stats().news_total == 0


def test_subprocess_timeout_is_reported(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("akshare", 1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(AkShareFeedError, match="超时"):
        AkShareFeedClient(timeout_seconds=1).fetch("akshare_global_em", 1)


def test_subprocess_failure_retries_with_bounded_attempts(monkeypatch):
    attempts = []
    record = parse_akshare_feed_item(row(), EM, NOW)
    payload = {
        "records": [record.model_dump(mode="json")],
        "errors": [],
        "fetched_count": 1,
        "not_collected_count": 0,
    }

    def run(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            return subprocess.CompletedProcess("akshare", 1, stdout="", stderr="temporary")
        import json
        return subprocess.CompletedProcess("akshare", 0, stdout=json.dumps(payload), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr("app.finsight.akshare_feeds.time.sleep", lambda _: None)
    result = AkShareFeedClient(max_attempts=2).fetch("akshare_global_em", 1)
    assert len(attempts) == 2
    assert result.records[0].news_id == record.news_id


def test_akshare_api_lists_sources_and_collects(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_akshare_feed_item(row(), EM, NOW)
    service = AkShareFeedService(store, FakeClient(StockNewsFetchResult([record], [], 1)))
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), akshare_feeds=service))
    client = TestClient(app)
    sources = client.get("/api/finsight/sources/akshare")
    assert sources.status_code == 200
    assert len(sources.json()) == 5
    response = client.post("/api/finsight/collections/akshare/akshare_global_em", json={"limit": 1})
    assert response.status_code == 200
    assert response.json()["inserted_count"] == 1
    assert client.post(
        "/api/finsight/collections/akshare/missing", json={"limit": 1}
    ).status_code == 404


def test_scheduler_includes_extension_sources_and_preserves_failures(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_akshare_feed_item(row(), EM, NOW)
    service = AkShareFeedService(store, FakeClient(StockNewsFetchResult([record], [], 1)))
    scheduler = FinSightScheduler(
        FinSightIngestionService(store, object()),
        SchedulerRepository(tmp_path / "finsight.db"),
        sources=[],
        collectors={"akshare_global_em": lambda: service.collect("akshare_global_em", 1)},
    )
    result = scheduler.run_once()
    assert result.status == "available"
    assert result.feed_count == 1
    assert result.collection_count == 1
    assert store.stats().news_total == 1
    assert scheduler.status().feed_ids == ["akshare_global_em"]


def test_company_scheduler_alias_does_not_bypass_disabled_configuration(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    scheduler = FinSightScheduler(
        FinSightIngestionService(store, object()),
        SchedulerRepository(tmp_path / "finsight.db"),
        sources=SOURCES,
    )
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), scheduler=scheduler))
    client = TestClient(app)
    assert client.get("/api/finsight/companies/scheduler").status_code == 200
    assert client.post("/api/finsight/companies/scheduler", json={"enabled": True}).status_code == 403
    assert client.post("/api/finsight/companies/scheduler", json={"enabled": False}).status_code == 200

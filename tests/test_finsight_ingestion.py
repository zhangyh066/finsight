import sqlite3
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.fetcher import FeedFetchError, FetchResult, HttpxFeedFetcher
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.router import create_finsight_router
from app.finsight.rss import canonicalize_url, parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)
SOURCE = SOURCES[0]


def xml_item(title="真实标题", url="https://www.stats.gov.cn/sj/zxfb/202611/t1.html", content="正文", published="2026-11-24 09:30:00"):
    return f"""<item><title><![CDATA[{title}]]></title><link>{url}</link>
    <guid>fixture-id</guid><pubDate>{published}</pubDate>
    <description><![CDATA[{content}]]></description><docId>doc-1</docId></item>"""


def feed(*items):
    return ('<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>' +
            "".join(items) + "</channel></rss>").encode()


def parsed_record(**changes):
    values = {
        "title": "新闻标题",
        "url": "https://www.stats.gov.cn/sj/zxfb/202611/t1.html",
        "content": "新闻正文",
        "published": "2026-11-24 09:30:00",
    }
    values.update(changes)
    records, errors, count = parse_feed(feed(xml_item(**values)), SOURCE, NOW)
    assert count == 1 and not errors
    return records[0]


def test_parse_rss_preserves_source_time_content_and_document_id():
    record = parsed_record(
        title="<b>宏观数据</b>",
        content="第一段<script>bad()</script><p>第二段&nbsp;内容</p>",
    )
    assert record.title == "宏观数据"
    assert record.content == "第一段 第二段 内容"
    assert "bad()" not in record.content
    assert record.published_at == datetime(2026, 11, 24, 1, 30, tzinfo=timezone.utc)
    assert record.published_at_precision == "datetime"
    assert record.source_item_id == "doc-1"
    assert record.content_scope == "excerpt"


def test_missing_date_and_content_remain_partial_without_time_substitution():
    record = parsed_record(content="", published="")
    assert record.content == ""
    assert record.published_at is None
    assert record.published_at_precision == "missing"
    assert record.processing_status == "partial"
    assert record.collected_at == NOW
    assert any("未使用采集时间替代" in item for item in record.limitations)


def test_item_host_allowlist_rejects_cross_host_and_credentials():
    records, errors, count = parse_feed(feed(
        xml_item(url="https://evil.example/news"),
        xml_item(url="https://user:pass@www.stats.gov.cn/news"),
        xml_item(url="https://www.stats.gov.cn/valid"),
    ), SOURCE, NOW)
    assert count == 3
    assert len(records) == 1
    assert records[0].canonical_url == "https://www.stats.gov.cn/valid"
    assert len(errors) == 2


def test_canonical_url_removes_only_tracking_parameters():
    source = SOURCE
    url = canonicalize_url(
        "/sj/zxfb/a.html?utm_source=feed&id=7&spm=abc#section", source
    )
    assert url == "https://www.stats.gov.cn/sj/zxfb/a.html?id=7"
    with pytest.raises(ValueError, match="白名单"):
        canonicalize_url("http://127.0.0.1/admin", source)


def test_store_is_idempotent_and_preserves_changed_content_revision(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    first = parsed_record()
    assert store.upsert(first) == "inserted"
    assert store.upsert(first.model_copy(update={"collected_at": NOW + timedelta(hours=1)})) == "unchanged"
    changed = first.model_copy(update={
        "title": "更新后的标题",
        "content": "更新后的正文",
        "content_hash": None,
        "collected_at": NOW + timedelta(hours=2),
    })
    from app.services.deduplication import content_fingerprint
    changed = changed.model_copy(update={"content_hash": content_fingerprint(changed.content)})
    assert store.upsert(changed) == "updated"
    with sqlite3.connect(tmp_path / "finsight.db") as connection:
        revisions = connection.execute("SELECT COUNT(*) FROM news_revisions").fetchone()[0]
        total = connection.execute("SELECT COUNT(*) FROM news").fetchone()[0]
    assert revisions == 1
    assert total == 1
    assert store.get(first.news_id).title == "更新后的标题"


def test_exact_content_duplicate_does_not_infer_origin(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    first = parsed_record()
    second = parsed_record(url="https://www.stats.gov.cn/reprint")
    store.upsert(first)
    store.upsert(second)
    stored = store.get(second.news_id)
    assert stored.duplicate_of == first.news_id
    assert stored.source_id == second.source_id
    assert stored.publisher == second.publisher


def test_store_filters_dates_literal_query_and_pagination(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    first = parsed_record(title="增长率 100%", url="https://www.stats.gov.cn/a")
    second = parsed_record(
        title="其他标题",
        url="https://www.stats.gov.cn/b",
        published="2026-11-20 09:30:00",
    )
    store.upsert(first)
    store.upsert(second)
    assert store.count(q="100%") == 1
    assert store.count(q="增长率") == 1
    assert store.count(source_id="missing") == 0
    assert store.count(published_after=datetime(2026, 11, 21, tzinfo=timezone.utc)) == 1
    page = store.list(limit=1, offset=1)
    assert len(page) == 1
    assert page[0].news_id == second.news_id


def test_fetcher_rejects_redirect_and_oversized_response():
    redirect = HttpxFeedFetcher(transport=httpx.MockTransport(
        lambda request: httpx.Response(302, headers={"location": "http://127.0.0.1/news"})
    ))
    with pytest.raises(FeedFetchError, match="重定向"):
        redirect.fetch(SOURCE)
    oversized = HttpxFeedFetcher(max_bytes=4, transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"<rss>too large</rss>")
    ))
    with pytest.raises(FeedFetchError, match="超过"):
        oversized.fetch(SOURCE)


class StaticFetcher:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error

    def fetch(self, source):
        if self.error:
            raise FeedFetchError(self.error)
        return FetchResult(content=self.payload, http_status=200)


def test_collection_keeps_valid_items_and_records_partial_failure(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    payload = feed(xml_item(), xml_item(url="https://evil.example/news"))
    service = FinSightIngestionService(store, StaticFetcher(payload))
    run = service.collect("stats_zxfb")
    assert run.status == "partial"
    assert run.fetched_count == 2
    assert run.accepted_count == 1
    assert run.inserted_count == 1
    assert run.error_count == 1
    assert run.skipped_count == 1
    assert store.stats().news_total == 1


def test_collection_failure_is_explicit_and_does_not_create_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    service = FinSightIngestionService(store, StaticFetcher(error="network down"))
    run = service.collect("stats_zxfb")
    assert run.status == "error"
    assert run.accepted_count == 0
    assert run.errors == ["network down"]
    assert store.stats().news_total == 0
    assert store.list_runs()[0].status == "error"


def test_repeated_collection_is_idempotent(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    service = FinSightIngestionService(store, StaticFetcher(feed(xml_item())))
    first = service.collect("stats_zxfb")
    second = service.collect("stats_zxfb")
    assert first.inserted_count == 1
    assert second.unchanged_count == 1
    assert second.status == "available"
    assert store.stats().news_total == 1


def test_router_lists_searches_and_returns_real_stored_detail(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parsed_record(title="可查询标题")
    store.upsert(record)
    app = FastAPI()
    app.include_router(create_finsight_router(store, StaticFetcher(feed(xml_item()))))
    client = TestClient(app)
    response = client.get("/api/finsight/news", params={"q": "可查询"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["news_id"] == record.news_id
    detail = client.get(f"/api/finsight/news/{record.news_id}")
    assert detail.status_code == 200
    assert detail.json()["title"] == "可查询标题"
    assert client.get("/api/finsight/stats").json()["news_total"] == 1
    assert len(client.get("/api/finsight/sources").json()) == 3


def test_router_rejects_unknown_feed_and_naive_time_filter(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    app = FastAPI()
    app.include_router(create_finsight_router(store, StaticFetcher(feed(xml_item()))))
    client = TestClient(app)
    assert client.post("/api/finsight/collections/unknown").status_code == 404
    response = client.get("/api/finsight/news", params={"published_after": "2026-11-01T00:00:00"})
    assert response.status_code == 422
    assert "时区" in response.json()["detail"]

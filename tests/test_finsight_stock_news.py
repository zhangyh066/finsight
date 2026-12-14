from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from app.finsight.models import StockNewsCollectionRequest
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import (
    AkShareStockNewsClient,
    AkShareStockNewsService,
    StockNewsFetchError,
    StockNewsFetchResult,
    parse_stock_news_item,
)
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc)


def row(**changes):
    values = {
        "关键词": "300750",
        "新闻标题": "宁德时代发布真实公告",
        "新闻内容": "宁德时代发布一份有明确来源的公告摘要。",
        "发布时间": "2026-12-02 20:50:54",
        "文章来源": "证券时报",
        "新闻链接": "http://finance.eastmoney.com/a/202612023945600995.html?utm_source=test",
    }
    values.update(changes)
    return values


class FakeResponse:
    def __init__(self, payload):
        import json
        self.text = "finsight(" + json.dumps(payload) + ")"

    def raise_for_status(self):
        return None


class FakeSearch:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def __call__(self, url, params, headers, timeout):
        import json
        query = json.loads(params["param"])
        self.calls.append(query)
        page_size = query["param"]["cmsArticleWebOld"]["pageSize"]
        return FakeResponse({"code": 0, "result": {"cmsArticleWebOld": self.rows[:page_size]}})


class FakeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def fetch(self, stock_code, limit):
        if self.error:
            raise self.error
        return self.result


def test_stock_news_preserves_real_publisher_time_url_and_excerpt_boundary():
    record = parse_stock_news_item(row(), "300750", NOW)
    assert record.publisher == "证券时报"
    assert record.source_id == "eastmoney_stock_news"
    assert record.source_type == "aggregated_news"
    assert record.source_item_id == "300750"
    assert record.published_at == datetime(2026, 12, 2, 12, 50, 54, tzinfo=timezone.utc)
    assert record.published_at_precision == "datetime"
    assert record.content_scope == "excerpt"
    assert record.content_rights == "excerpt_only"
    assert "utm_source" not in record.canonical_url
    assert record.collected_at == NOW
    assert any("不表示完整正文" in item for item in record.limitations)
    assert any("不证明来源独立" in item for item in record.limitations)


@pytest.mark.parametrize("field", ["新闻标题", "文章来源", "新闻链接"])
def test_required_source_fields_are_not_fabricated(field):
    with pytest.raises(ValueError):
        parse_stock_news_item(row(**{field: ""}), "300750", NOW)


@pytest.mark.parametrize("url", [
    "https://example.com/a/1.html",
    "https://user:pass@finance.eastmoney.com/a/1.html",
    "file:///tmp/news.txt",
])
def test_unsafe_or_unrelated_urls_are_rejected(url):
    with pytest.raises(ValueError):
        parse_stock_news_item(row(新闻链接=url), "300750", NOW)


def test_missing_time_or_content_remains_partial_without_substitution():
    record = parse_stock_news_item(row(发布时间="", 新闻内容=""), "300750", NOW)
    assert record.published_at is None
    assert record.published_at_precision == "missing"
    assert record.content_hash is None
    assert record.content_scope == "metadata_only"
    assert record.processing_status == "partial"
    assert record.collected_at == NOW


def test_legitimate_nan_title_is_not_confused_with_numeric_missing_value():
    assert parse_stock_news_item(row(新闻标题="NAN"), "300750", NOW).title == "NAN"
    with pytest.raises(ValueError, match="文章来源缺失"):
        parse_stock_news_item(row(文章来源=float("nan")), "300750", NOW)


def test_akshare_client_requests_latest_fifty_and_normalizes_real_rows():
    upstream = [{
        "code": str(202612143954732339 - index),
        "title": f"<em>招商银行</em>新闻{index}",
        "content": "招商银行公告摘要",
        "date": f"2026-12-{14 - index:02d} 09:30:00",
        "mediaName": "证券时报",
    } for index in range(2)]
    search = FakeSearch(upstream)
    result = AkShareStockNewsClient(search_get=search).fetch("600036", limit=50)
    query = search.calls[0]["param"]["cmsArticleWebOld"]
    assert query["pageSize"] == 50
    assert query["sort"] == "time"
    assert result.fetched_count == 2
    assert len(result.records) == 2
    assert result.records[0].title == "招商银行新闻0"
    assert result.records[0].source_item_id == "600036"
    assert result.errors == []
    with pytest.raises(StockNewsFetchError, match="六位"):
        AkShareStockNewsClient(search_get=search).fetch("CATL")


def test_collection_is_idempotent_and_does_not_generate_news_for_empty_upstream(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_stock_news_item(row(), "300750", NOW)
    service = AkShareStockNewsService(store, FakeClient(StockNewsFetchResult([record], [], 1)))
    first = service.collect("300750")
    second = service.collect("300750")
    assert first.inserted_count == 1
    assert second.unchanged_count == 1
    assert store.stats().news_total == 1

    empty_store = SQLiteFinSightStore(tmp_path / "empty.db")
    empty = AkShareStockNewsService(
        empty_store, FakeClient(StockNewsFetchResult([], [], 0))
    ).collect("300750")
    assert empty.status == "available"
    assert empty.accepted_count == 0
    assert empty_store.stats().news_total == 0
    assert any("未生成替代新闻" in item for item in empty.limitations)


def test_user_requested_limit_is_not_reported_as_collection_failure(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_stock_news_item(row(), "300750", NOW)
    service = AkShareStockNewsService(store, FakeClient(
        StockNewsFetchResult([record], [], 2, not_collected_count=1)
    ))
    result = service.collect("300750", limit=1)
    assert result.status == "available"
    assert result.error_count == 0
    assert result.skipped_count == 1
    assert any("不属于失败" in item for item in result.limitations)


def test_collection_failure_is_explicit(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    service = AkShareStockNewsService(
        store, FakeClient(error=StockNewsFetchError("network down"))
    )
    result = service.collect("300750")
    assert result.status == "error"
    assert result.errors == ["network down"]
    assert store.stats().news_total == 0


def test_stock_news_api_uses_validated_request(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = parse_stock_news_item(row(), "300750", NOW)
    service = AkShareStockNewsService(store, FakeClient(StockNewsFetchResult([record], [], 1)))
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), stock_news=service))
    client = TestClient(app)
    response = client.post("/api/finsight/stock-news/collections", json={"stock_code": "300750"})
    assert response.status_code == 200
    assert response.json()["inserted_count"] == 1
    assert client.post(
        "/api/finsight/stock-news/collections", json={"stock_code": "CATL"}
    ).status_code == 422
    with pytest.raises(ValueError):
        StockNewsCollectionRequest(stock_code="30075")


@settings(max_examples=20)
@given(
    title=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=80).filter(str.strip),
    extra=st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=0, max_size=5000),
)
def test_parser_never_exceeds_excerpt_or_loses_source_identity(title, extra):
    record = parse_stock_news_item(row(新闻标题=title, 新闻内容=extra), "300750", NOW)
    assert len(record.content) <= 4000
    assert record.publisher == "证券时报"
    assert record.source_item_id == "300750"
    assert record.news_id.startswith("news:")

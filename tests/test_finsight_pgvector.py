import socket
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import numpy as np
import psycopg
import pytest

from app.finsight.embedding_worker import EmbeddingWorker
from app.finsight.pgvector_retrieval import PgVectorRetrieval
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.retrieval import RetrievalError
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES


NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def make_news(name, title, content):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title>
    <link>https://www.stats.gov.cn/{name}</link><pubDate>2026-11-27 09:30:00</pubDate>
    <description>{content}</description></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


class FakeStore:
    def __init__(self, rows, current=True):
        self.rows = rows
        self.current = current
        self.calls = []

    def status(self, expected):
        if self.current is None:
            raise RuntimeError("database down")
        return {
            "current": self.current,
            "n_documents": len(self.rows),
            "manifest_hash": "a" * 64,
            "model_name": "BAAI/bge-small-zh-v1.5",
            "dimensions": 2,
        }

    def search_semantic(self, vector, **filters):
        self.calls.append((vector, filters))
        return self.rows


class FakeEncoder:
    allowed_root = None

    def _run(self, payload):
        return {"vector": [1.0, 0.0], "terms": ["人工智能"], "llm_called": False}


def row(record, score):
    return {
        "news_id": record.news_id,
        "canonical_url": record.canonical_url,
        "source_id": record.source_id,
        "feed_id": record.feed_id,
        "title": record.title,
        "content": record.content,
        "published_at": record.published_at,
        "record_json": {"content_scope": record.content_scope},
        "semantic_score": score,
    }


def test_pgvector_search_combines_database_similarity_and_lexical_rrf():
    first = make_news("a", "人工智能制造", "人工智能产业动态")
    second = make_news("b", "货币政策", "存款准备金率调整")
    store = FakeStore([row(first, 0.8), row(second, 0.7)])
    response = PgVectorRetrieval(store, FakeEncoder()).search(
        [first, second], "人工智能", top_k=2
    )
    assert response.hits[0].news_id == first.news_id
    assert response.hits[0].semantic_score == 0.8
    assert response.hits[0].recall_sources == "vector+lexical"
    assert response.retrieval_method == "hybrid_rrf"
    assert store.calls[0][0] == [1.0, 0.0]


def test_pgvector_store_uses_vector_operator_with_parameters(tmp_path):
    calls = []

    class Result:
        def fetchall(self):
            return []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, parameters=None):
            calls.append((sql, parameters))
            return Result()

    store = PgVectorNewsStore("postgresql://unused", connection_factory=lambda: Connection())
    result = store.search_semantic([1.0, 0.0], feed_id="stats_zxfb")
    assert result == []
    sql, parameters = calls[0]
    assert "embedding <=> %s::vector" in sql
    assert parameters[0] == "[1,0]"
    assert parameters[1] == "stats_zxfb"


def test_pgvector_upsert_reuses_caller_transaction_and_document_count():
    calls = []

    class Connection:
        def __init__(self):
            self.transactions = 0

        @contextmanager
        def transaction(self):
            self.transactions += 1
            yield self

        def execute(self, sql, parameters=None):
            calls.append((sql, parameters))

    connection = Connection()
    store = PgVectorNewsStore(
        "postgresql://unused",
        connection_factory=lambda: pytest.fail("不应另开数据库连接"),
    )
    store.upsert(
        make_news("a", "人工智能制造", "人工智能产业动态"),
        [1.0, 0.0], "b" * 64, "fixture-bge",
        connection=connection, document_count=1,
    )
    assert connection.transactions == 1
    assert len(calls) == 5
    assert any(sql.startswith("INSERT INTO news_index_documents") for sql, _ in calls)
    metadata = next(parameters for sql, parameters in calls if sql.startswith("UPDATE index_metadata"))
    assert metadata == ("b" * 64, 1, 2, "fixture-bge")


def test_pgvector_stale_index_is_rejected():
    record = make_news("a", "人工智能制造", "人工智能产业动态")
    store = FakeStore([row(record, 0.8)], current=False)
    with pytest.raises(RetrievalError) as error:
        PgVectorRetrieval(store, FakeEncoder()).search([record], "人工智能")
    assert error.value.code == "index_stale"


def test_pgvector_status_missing_and_error():
    missing = FakeStore([], current=None)
    missing.status = lambda expected: None
    assert PgVectorRetrieval(missing, FakeEncoder()).status([]).status == "missing"
    error = FakeStore([], current=None)
    error.status = lambda expected: (_ for _ in ()).throw(RuntimeError("down"))
    assert PgVectorRetrieval(error, FakeEncoder()).status([]).status == "error"


def test_analyze_query_returns_normalized_vector_and_terms():
    class Embedder:
        def encode(self, texts):
            return np.array([[3.0, 4.0]])

    worker = EmbeddingWorker(Embedder(), lambda text: ["人工智能"] if "人工智能" in text else [])
    result = worker.analyze_query({"query": "人工智能制造"})
    assert result["vector"] == pytest.approx([0.6, 0.8])
    assert result["terms"] == ["人工智能"]
    assert result["llm_called"] is False


def test_pgvector_initialize_uses_bounded_connect_timeout(monkeypatch):
    calls = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        @contextmanager
        def transaction(self):
            yield self

        def execute(self, sql, parameters=None):
            return None

    def connect(dsn, **kwargs):
        calls.append((dsn, kwargs))
        return Connection()

    monkeypatch.setattr("app.finsight.pgvector_store.psycopg.connect", connect)
    PgVectorNewsStore("postgresql://unused", connect_timeout=7).initialize()
    assert calls == [("postgresql://unused", {"connect_timeout": 7})]


@pytest.mark.parametrize("timeout", [0, -1, 61])
def test_pgvector_rejects_invalid_connect_timeout(timeout):
    with pytest.raises(ValueError, match="1–60 秒"):
        PgVectorNewsStore("postgresql://unused", connect_timeout=timeout)


def test_pgvector_unavailable_loopback_port_fails_within_timeout():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    store = PgVectorNewsStore(
        f"postgresql://postgres@127.0.0.1:{port}/finsight",
        connect_timeout=1,
    )
    started = time.monotonic()
    with pytest.raises(psycopg.OperationalError):
        store.initialize()
    assert time.monotonic() - started < 10


def test_pgvector_complete_stale_snapshot_is_searchable_and_bound_to_manifest():
    record = make_news("a", "人工智能制造", "人工智能产业动态")
    snapshot_row = {
        **row(record, 0.8),
        "snapshot_record": record.model_dump(mode="json"),
    }
    store = FakeStore([snapshot_row], current=False)
    original_status = store.status

    def status(expected):
        return {
            **original_status(expected),
            "snapshot_complete": True,
            "created_at": NOW,
        }

    store.status = status
    response = PgVectorRetrieval(store, FakeEncoder()).search([record], "人工智能")
    assert response.snapshot_current is False
    assert response.snapshot_created_at == NOW
    assert response.manifest_hash == "a" * 64
    assert response.hits[0].snapshot_record.news_id == record.news_id
    assert store.calls[0][1]["use_snapshots"] is True


def test_pgvector_snapshot_query_does_not_join_current_news_table():
    calls = []

    class Result:
        def fetchall(self):
            return []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql, parameters=None):
            calls.append((sql, parameters))
            return Result()

    store = PgVectorNewsStore("postgresql://unused", connection_factory=lambda: Connection())
    assert store.search_semantic([1.0, 0.0], use_snapshots=True) == []
    sql, _ = calls[0]
    assert "FROM news_index_documents" in sql
    assert "JOIN news n" not in sql
    assert "snapshot_record" in sql

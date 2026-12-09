import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.embedding_worker import EmbeddingWorker
from app.finsight.retrieval import BgeNewsRetrieval, RetrievalError
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.services.deduplication import content_fingerprint


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


class FakeEmbedder:
    def encode(self, texts):
        vectors = []
        for text in texts:
            if "人工智能" in text:
                vectors.append([1.0, 0.0])
            elif "货币" in text:
                vectors.append([0.0, 1.0])
            else:
                vectors.append([0.7, 0.7])
        return np.array(vectors, dtype=np.float32)


def fake_tokenize(text):
    return [term for term in ["人工智能", "制造", "专项", "行动", "货币政策", "存款准备金率"] if term in text]


def document(index, title, text, feed_id="stats_zxfb"):
    return {
        "news_id": f"news:{index:024x}",
        "title": title,
        "text": text,
        "canonical_url": f"https://www.stats.gov.cn/news/{index}",
        "source_id": "stats_gov_cn",
        "feed_id": feed_id,
        "published_at": "2026-11-27T02:00:00+00:00",
        "content_scope": "excerpt",
    }


def build_request(tmp_path, manifest="a" * 64):
    return {
        "action": "build",
        "allowed_root": str(tmp_path),
        "manifest_hash": manifest,
        "documents": [
            document(1, "人工智能制造", "人工智能产业动态"),
            document(2, "货币政策", "存款准备金率调整"),
            document(3, "其他", "一般公司新闻", feed_id="chinanews_finance"),
        ],
    }


def test_worker_build_is_idempotent_and_search_filters_hits(tmp_path):
    worker = EmbeddingWorker(FakeEmbedder(), fake_tokenize)
    request = build_request(tmp_path)
    built = worker.build(request)
    assert built["status"] == "available"
    assert built["n_documents"] == 3
    assert built["dimensions"] == 2
    assert built["llm_called"] is False
    assert worker.build(request)["status"] == "already_current"
    result = worker.search({
        "action": "search",
        "allowed_root": str(tmp_path),
        "expected_manifest_hash": "a" * 64,
        "query": "人工智能",
        "top_k": 1,
    })
    assert result["status"] == "available"
    assert result["hits"][0]["news_id"] == "news:000000000000000000000001"
    assert result["retrieval_method"] == "hybrid_rrf"
    assert result["hits"][0]["recall_sources"] == "vector+lexical"
    assert result["hits"][0]["semantic_score"] == 1
    assert result["hits"][0]["lexical_score"] > 0
    filtered = worker.search({
        "action": "search",
        "allowed_root": str(tmp_path),
        "expected_manifest_hash": "a" * 64,
        "query": "人工智能",
        "top_k": 5,
        "feed_id": "chinanews_finance",
    })
    assert len(filtered["hits"]) == 1
    assert filtered["hits"][0]["feed_id"] == "chinanews_finance"


def test_hybrid_preserves_exact_terms_without_inventing_missing_phrases(tmp_path):
    worker = EmbeddingWorker(FakeEmbedder(), fake_tokenize)
    worker.build(build_request(tmp_path))
    result = worker.search({
        "action": "search",
        "allowed_root": str(tmp_path),
        "expected_manifest_hash": "a" * 64,
        "query": "货币政策 存款准备金率",
        "top_k": 3,
    })
    assert result["hits"][0]["news_id"] == "news:000000000000000000000002"
    assert result["hits"][0]["recall_sources"] == "vector+lexical"
    assert result["lexical_hit_count"] == 1
    assert all("存款准备金率" not in hit["title"] for hit in result["hits"])


def test_worker_reads_last_successful_snapshot_but_strict_mode_rejects_stale(tmp_path):
    worker = EmbeddingWorker(FakeEmbedder(), fake_tokenize)
    worker.build(build_request(tmp_path))
    result = worker.search({
        "action": "search",
        "allowed_root": str(tmp_path),
        "expected_manifest_hash": "b" * 64,
        "query": "人工智能",
    })
    assert result["status"] == "available"
    assert result["snapshot_current"] is False
    assert result["manifest_hash"] == "a" * 64
    assert result["snapshot_created_at"]
    with pytest.raises(ValueError, match="index_stale"):
        worker.search({
            "action": "search",
            "allowed_root": str(tmp_path),
            "expected_manifest_hash": "b" * 64,
            "require_current": True,
            "query": "人工智能",
        })
    with pytest.raises(ValueError, match="invalid_query"):
        worker.search({
            "action": "search",
            "allowed_root": str(tmp_path),
            "expected_manifest_hash": "a" * 64,
            "query": " ",
        })


def make_news(text="人工智能制造新闻"):
    payload = f"""<rss version="2.0"><channel><item><title>人工智能制造</title>
    <link>https://www.stats.gov.cn/sj/zxfb/202611/t1.html</link>
    <pubDate>2026-11-24 09:30:00</pubDate><description>{text}</description>
    <docId>doc-1</docId></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


class NoFetch:
    def fetch(self, source):
        raise AssertionError("检索测试不应采集新闻")


def test_router_uses_versioned_index_and_labels_stale_snapshot(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    retrieval = BgeNewsRetrieval(tmp_path / "mineru", tmp_path / "python.exe", tmp_path)
    worker = EmbeddingWorker(FakeEmbedder(), fake_tokenize)

    def handle(payload):
        try:
            return worker.handle(payload)
        except ValueError as exc:
            if str(exc) == "index_stale":
                raise RetrievalError("index_stale", str(exc)) from exc
            raise

    retrieval._run = handle
    assert retrieval.build(store.list(limit=100))["status"] == "available"
    assert retrieval.status(store.list(limit=100)).status == "available"
    app = FastAPI()
    app.include_router(create_finsight_router(store, NoFetch(), retrieval=retrieval))
    client = TestClient(app)
    status = client.get("/api/finsight/retrieval/status")
    assert status.status_code == 200
    assert status.json()["n_documents"] == 1
    result = client.get("/api/finsight/retrieval/search", params={"q": "人工智能"})
    assert result.status_code == 200
    assert result.json()["hits"][0]["news_id"] == record.news_id
    changed = record.model_copy(update={
        "content": "更新后的正文",
        "content_hash": content_fingerprint("更新后的正文"),
    })
    store.upsert(changed)
    assert retrieval.status(store.list(limit=100)).status == "stale"
    stale = client.get("/api/finsight/retrieval/search", params={"q": "人工智能"})
    assert stale.status_code == 200
    assert stale.json()["snapshot_current"] is False
    assert stale.json()["snapshot_created_at"]
    assert stale.json()["hits"][0]["excerpt"] == record.content
    assert "不包含尚未重建" in " ".join(stale.json()["limitations"])


def test_retrieval_adapter_forces_cpu_offline_and_clears_llm_env(monkeypatch, tmp_path):
    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    captured = {}
    adapter = BgeNewsRetrieval(tmp_path / "mineru", python, tmp_path)

    def run(command, **kwargs):
        captured.update(kwargs)
        manifest = adapter.manifest([])
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({
                "status": "missing",
                "query": "测试",
                "hits": [],
                "manifest_hash": manifest,
                "model_name": "BAAI/bge-small-zh-v1.5",
                "retrieval_method": "hybrid_rrf",
                "llm_called": False,
            }),
            stderr="",
        )

    monkeypatch.setattr("app.finsight.retrieval.subprocess.run", run)
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-secret")
    monkeypatch.setenv("RAG_LLM_MODEL", "fixture-model")
    result = adapter.search([], "测试")
    assert result.status == "missing"
    assert captured["env"]["CUDA_VISIBLE_DEVICES"] == ""
    assert captured["env"]["HF_HUB_OFFLINE"] == "1"
    assert "OPENAI_API_KEY" not in captured["env"]
    assert "RAG_LLM_MODEL" not in captured["env"]
    payload = json.loads(captured["input"])
    assert payload["action"] == "search"
    assert captured["timeout"] == 300


def test_retrieval_status_is_missing_before_build(tmp_path):
    adapter = BgeNewsRetrieval(tmp_path / "mineru", tmp_path / "python.exe", tmp_path)
    status = adapter.status([])
    assert status.status == "missing"
    assert status.n_documents == 0
    assert not status.current


def test_retrieval_status_rejects_incomplete_index(tmp_path):
    root = tmp_path / "finsight_news_index"
    root.mkdir()
    (root / "current.json").write_text(json.dumps({"version": "a" * 64}), encoding="utf-8")
    adapter = BgeNewsRetrieval(tmp_path / "mineru", tmp_path / "python.exe", tmp_path)
    status = adapter.status([])
    assert status.status == "error"
    assert not status.current

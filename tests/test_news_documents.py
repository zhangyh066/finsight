from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapters.errors import AdapterError
from app.adapters.news_store import NewsStore
from app.main import app
from app.schemas import (
    CompanyProfile,
    CompanyResolution,
    NewsInput,
)
from app.services.documents import DocumentService
from app.services.evidence import document_evidence, news_evidence
from app.services.news import NewsService


def profile():
    return CompanyProfile(
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        resolution=CompanyResolution(
            match_type="Stock Code",
            score=1.0,
            raw_name="300750",
        ),
        source_locator="EFDW GET /api/company/300750",
    )


class FakeCompanies:
    def get(self, stock_code):
        return SimpleNamespace(profile=profile())


class FakeFinCUGE:
    def __init__(self):
        self.calls = 0

    def analyze(self, text, event_type="无"):
        self.calls += 1
        results = {}
        for task in ("emotion", "newscat", "entity"):
            results[task] = {
                "status": "completed",
                "task": task,
                "answer": {"emotion": "中性", "newscat": "公司", "entity": "宁德时代"}[task],
                "raw": "raw",
                "confidence": 0.8,
                "decision": "hint",
                "decision_reason": "test_fixture",
                "schema_valid": True,
                "request_id": f"fixture-{task}",
                "wall_ms": 10,
            }
        return results


def news_input():
    return NewsInput(
        stock_code="300750",
        title="单元测试夹具标题",
        text="仅用于临时目录单元测试的文本，不进入真实企业证据。",
        source="测试夹具",
        published_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        url="https://example.com/test-fixture",
    )


def test_news_analysis_persists_original_text_and_raw_model_outputs(tmp_path):
    store = NewsStore(tmp_path)
    fincuge = FakeFinCUGE()
    service = NewsService(FakeCompanies(), fincuge, store)

    record = service.analyze(news_input())
    service.analyze(news_input())
    stored = store.list("cn_share:300750")

    assert len(stored) == 1
    assert stored[0].article.text == news_input().text
    assert stored[0].article.url == news_input().url
    assert stored[0].analysis.emotion.raw_response["request_id"] == "fixture-emotion"
    assert fincuge.calls == 2
    evidence = news_evidence(record)
    assert evidence[0].source == "测试夹具"
    assert str(evidence[0].url) == "https://example.com/test-fixture"
    assert "不构成股票涨跌预测" in evidence[1].limitations[0]


def test_news_requires_traceable_original_url():
    with pytest.raises(ValidationError):
        NewsInput.model_validate({**news_input().model_dump(), "url": "not-a-url"})


def test_document_results_are_research_reference_not_company_facts():
    class FakeMinerU:
        def search(self, query, top_k):
            return {"documents": [{
                "doc_name": "学术文献.pdf",
                "heading": "研究方法",
                "excerpt": "真实索引片段夹具",
                "index": 1,
                "chunk_id": 10,
                "retrieval_score": 0.03,
                "recall_sources": "向量+词法",
                "quality": "YES",
            }]}

    documents = DocumentService(FakeMinerU()).search("财务指标", 1, "cn_share:300750")

    assert documents[0].knowledge_scope == "research_reference"
    assert documents[0].company_id == "cn_share:300750"
    assert document_evidence(documents[0]).kind == "research_reference"
    assert "不作为企业公告" in document_evidence(documents[0]).limitations[0]


def test_empty_news_is_explicitly_missing(monkeypatch):
    from app import main

    monkeypatch.setattr(main.news_service, "list", lambda stock_code: [])
    response = TestClient(app).get("/api/news", params={"stock_code": "300750"})

    assert response.status_code == 200
    assert response.json()["status"] == "missing"
    assert response.json()["data"] == []


def test_upload_rejects_non_text_files_before_inference(monkeypatch):
    from app import main

    def forbidden(*args, **kwargs):
        raise AssertionError("不应进入模型分析")

    monkeypatch.setattr(main.news_service, "analyze", forbidden)
    response = TestClient(app).post(
        "/api/news/upload",
        data={
            "stock_code": "300750",
            "title": "测试",
            "source": "测试",
            "published_at": "2026-01-01T00:00:00Z",
            "url": "https://example.com/test",
        },
        files={"file": ("fixture.pdf", b"pdf", "application/pdf")},
    )

    assert response.status_code == 400


def test_fincuge_failure_does_not_persist_unanalyzed_news(tmp_path):
    class FailedFinCUGE:
        def analyze(self, text, event_type="无"):
            raise AdapterError("FinCUGE", "unavailable", "测试模型中断")

    store = NewsStore(tmp_path)
    service = NewsService(FakeCompanies(), FailedFinCUGE(), store)

    with pytest.raises(AdapterError, match="测试模型中断"):
        service.analyze(news_input())

    assert store.list() == []
    assert not store.path.exists()


def test_valid_txt_upload_decodes_and_saves_complete_analysis(monkeypatch, tmp_path):
    from app import main

    service = NewsService(FakeCompanies(), FakeFinCUGE(), NewsStore(tmp_path))
    monkeypatch.setattr(main, "news_service", service)
    response = TestClient(app).post(
        "/api/news/upload",
        data={
            "stock_code": "300750",
            "title": "TXT 上传测试夹具",
            "source": "测试夹具",
            "published_at": "2026-01-01T00:00:00+08:00",
            "published_at_precision": "date",
            "url": "https://example.com/upload-fixture",
            "event_type": "无",
        },
        files={"file": ("fixture.txt", "仅用于上传测试的文本。".encode("utf-8"), "text/plain")},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["article"]["text"] == "仅用于上传测试的文本。"
    assert payload["data"]["article"]["published_at_precision"] == "date"
    assert payload["data"]["analysis"]["emotion"]["request_id"] == "fixture-emotion"
    assert len(service.store.list()) == 1


def test_efdw_failure_uses_error_envelope_not_fake_company(monkeypatch):
    from app import main

    def unavailable(stock_code):
        raise AdapterError("EFDW", "unavailable", "测试 EFDW 中断")

    monkeypatch.setattr(main.company_resolver, "get", unavailable)
    response = TestClient(app).get("/api/companies/300750/profile")

    assert response.status_code == 503
    payload = response.json()
    assert payload["status"] == "error"
    assert payload["data"] is None
    assert payload["errors"][0]["source"] == "EFDW"

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.main import app
from app.schemas import CompanyProfile, CompanyResolution
from app.services.news import NewsService
from app.services.uploads import SecureUploadService


class FakeCompanies:
    def get(self, stock_code):
        return SimpleNamespace(profile=CompanyProfile(
            company_id="cn_share:300750",
            stock_code="300750",
            company_name="宁德时代",
            resolution=CompanyResolution(match_type="Stock Code", score=1.0, raw_name=stock_code),
            source_locator="EFDW test",
        ))


class FakeFinCUGE:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def analyze(self, text, event_type="无"):
        self.calls += 1
        if self.fail:
            raise AdapterError("FinCUGE", "inference_failed", "测试推理失败")
        results = {}
        for task in ("emotion", "newscat", "entity"):
            results[task] = {
                "task": task,
                "answer": "测试",
                "decision": "hint",
                "decision_reason": "test",
                "request_id": f"secure-{task}",
                "raw_response": {"request_id": f"secure-{task}"},
            }
        return results


def service(store, fail=False):
    return NewsService(FakeCompanies(), FakeFinCUGE(fail), store)


def valid_form():
    return {
        "stock_code": "300750",
        "title": "真实材料上传流程测试",
        "source": "测试财经媒体",
        "publisher": "测试财经媒体",
        "published_at": "2026-03-10T00:00:00+08:00",
        "published_at_precision": "date",
        "url": "https://example.com/secure-upload",
        "event_type": "无",
        "source_name": "测试财经媒体",
        "source_type": "financial_media",
        "original_url": "https://example.com/secure-upload",
        "access_basis": "user_supplied",
        "content_rights": "full_text",
        "source_independence": "reprint",
        "verification_status": "original_checked",
        "verification_notes": "人工核对媒体转载说明与官方原始链接",
        "source_group_id": "source_group:company_release",
        "origin_publisher": "宁德时代",
        "document_type": "media_report",
        "reporting_period": "2025",
    }


def install(monkeypatch, tmp_path, fail=False):
    from app import main

    store = SQLiteNewsStore(tmp_path / "db")
    news_service = service(store, fail)
    upload_root = tmp_path / "uploads"
    monkeypatch.setattr(main, "news_service", news_service)
    monkeypatch.setattr(main, "upload_service", SecureUploadService(upload_root))
    return store, news_service, upload_root


def test_upload_ignores_path_traversal_filename_and_cleans_quarantine(monkeypatch, tmp_path):
    store, _, upload_root = install(monkeypatch, tmp_path)
    response = TestClient(app).post(
        "/api/materials/upload",
        data=valid_form(),
        files={"file": ("../../outside.txt", "有来源的正文".encode(), "text/plain")},
    )

    assert response.status_code == 200
    article = response.json()["data"]["article"]
    assert article["source_type"] == "financial_media"
    assert article["source_independence"] == "reprint"
    assert article["collection_method"] == "file_import"
    assert article["source_group_id"] == "source_group:company_release"
    assert len(store.list()) == 1
    assert not (tmp_path / "outside.txt").exists()
    assert list(upload_root.iterdir()) == []


def test_invalid_utf8_is_rejected_without_formal_record(monkeypatch, tmp_path):
    store, news_service, upload_root = install(monkeypatch, tmp_path)
    response = TestClient(app).post(
        "/api/materials/upload",
        data=valid_form(),
        files={"file": ("bad.txt", b"\xff\xfe", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "invalid_encoding"
    assert store.list() == []
    assert news_service.fincuge.calls == 0
    assert list(upload_root.iterdir()) == []


def test_oversized_upload_is_rejected_and_cleaned(monkeypatch, tmp_path):
    store, _, upload_root = install(monkeypatch, tmp_path)
    response = TestClient(app).post(
        "/api/materials/upload",
        data=valid_form(),
        files={"file": ("large.md", b"a" * 200001, "text/markdown")},
    )

    assert response.status_code == 413
    assert response.json()["errors"][0]["code"] == "file_too_large"
    assert store.list() == []
    assert list(upload_root.iterdir()) == []


def test_model_failure_cleans_upload_and_does_not_save(monkeypatch, tmp_path):
    store, _, upload_root = install(monkeypatch, tmp_path, fail=True)
    response = TestClient(app).post(
        "/api/materials/upload",
        data=valid_form(),
        files={"file": ("valid.txt", "模型将失败".encode(), "text/plain")},
    )

    assert response.status_code == 503
    assert store.list() == []
    assert list(upload_root.iterdir()) == []


def test_new_material_analysis_requires_content_rights(monkeypatch, tmp_path):
    store, news_service, _ = install(monkeypatch, tmp_path)
    payload = {
        "stock_code": "300750",
        "title": "权限缺失测试",
        "text": "不能进入模型",
        "source": "测试",
        "published_at": "2026-01-01T00:00:00Z",
        "url": "https://example.com/rights",
    }
    response = TestClient(app).post("/api/materials/analyze", json=payload)

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "content_rights_required"
    assert store.list() == []
    assert news_service.fincuge.calls == 0


def test_source_group_claim_requires_verification_notes(monkeypatch, tmp_path):
    store, news_service, _ = install(monkeypatch, tmp_path)
    payload = {
        "stock_code": "300750",
        "title": "来源组核查测试",
        "text": "不能直接进入来源组",
        "source": "测试",
        "published_at": "2026-01-01T00:00:00Z",
        "url": "https://example.com/group",
        "content_rights": "full_text",
        "source_group_id": "source_group:unchecked",
        "source_independence": "reprint",
    }
    response = TestClient(app).post("/api/materials/analyze", json=payload)

    assert response.status_code == 422
    assert store.list() == []
    assert news_service.fincuge.calls == 0


def test_platform_does_not_expose_efdw_write_routes():
    paths = app.openapi()["paths"]

    for path in ("/api/import", "/api/run-pipeline", "/api/refresh-data", "/api/run-quality"):
        assert path not in paths


def test_upload_invalid_provenance_returns_400_and_cleans_quarantine(monkeypatch, tmp_path):
    store, news_service, upload_root = install(monkeypatch, tmp_path)
    form = valid_form()
    form["verification_notes"] = ""
    response = TestClient(app).post(
        "/api/materials/upload",
        data=form,
        files={"file": ("valid.txt", "来源组缺少核查说明".encode(), "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "invalid_metadata"
    assert store.list() == []
    assert news_service.fincuge.calls == 0
    assert list(upload_root.iterdir()) == []

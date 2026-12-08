from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.maintenance import CORE_STEPS, STEPS
from app.finsight.models import RetrievalStatus
from app.finsight.retrieval import RetrievalError
from app.finsight.router import create_finsight_router
from app.finsight.store import SQLiteFinSightStore


class FakeRetrieval:
    def __init__(self, error=None):
        self.error = error
        self.build_count = 0

    def build(self, records):
        self.build_count += 1
        if self.error:
            raise self.error
        return {"status": "available"}

    def status(self, records):
        return RetrievalStatus(
            status="available",
            n_documents=len(records),
            manifest_hash="a" * 64,
            model_name="fixture-bge",
            dimensions=512,
            device="cpu",
            current=True,
            limitations=[],
        )


def test_web_core_pipeline_does_not_require_postgresql_migrations():
    core_names = [step.name for step in CORE_STEPS]
    assert core_names == ["analysis", "index", "topics", "events"]
    assert "vector" not in core_names
    assert "business" not in core_names
    assert [step.name for step in STEPS] == [
        "analysis", "index", "vector", "topics", "events", "business"
    ]


def test_index_can_be_rebuilt_without_running_fincuge(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    retrieval = FakeRetrieval()
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), retrieval=retrieval))
    response = TestClient(app).post("/api/finsight/retrieval/rebuild")
    assert response.status_code == 200
    assert response.json()["current"] is True
    assert retrieval.build_count == 1


def test_index_rebuild_failure_is_not_reported_as_success(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    retrieval = FakeRetrieval(RetrievalError("worker_failed", "index failed"))
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), retrieval=retrieval))
    response = TestClient(app).post("/api/finsight/retrieval/rebuild")
    assert response.status_code == 503
    assert "索引重建失败" in response.json()["detail"]


def test_maintenance_api_uses_core_steps(tmp_path, monkeypatch):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    calls = []

    def run(steps):
        calls.append(steps)
        return {"status": "available", "completed": True, "steps": [], "limitations": []}

    monkeypatch.setattr("app.finsight.router.run_maintenance", run)
    app = FastAPI()
    app.include_router(create_finsight_router(store, object()))
    response = TestClient(app).post("/api/finsight/maintenance/refresh")
    assert response.status_code == 200
    assert response.json()["completed"] is True
    assert calls == [CORE_STEPS]

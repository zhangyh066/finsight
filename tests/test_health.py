import json
import os
import subprocess
import sys

from fastapi.testclient import TestClient

from app.config import ROOT_DIR, Settings
from app.main import app
from app.schemas import DataStatus
from app.services import health


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


def test_health_endpoint_degrades_when_sidecars_are_unavailable(monkeypatch):
    def unavailable(*args, **kwargs):
        raise health.httpx.ConnectError("offline")

    monkeypatch.setattr(health.httpx, "get", unavailable)
    monkeypatch.setattr(health, "_mineru_health", lambda config: health.ServiceHealth(
        status=DataStatus.missing,
        detail="index missing",
    ))

    response = TestClient(app).get("/api/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "partial"
    assert payload["platform"]["status"] == "available"
    assert payload["dependencies"]["efdw"]["status"] == "error"


def test_mineru_health_reads_only_existing_index_metadata(tmp_path):
    index_dir = tmp_path / "data" / "rag_index"
    index_dir.mkdir(parents=True)
    (index_dir / "chunks.jsonl").write_text("", encoding="utf-8")
    (index_dir / "vectors.npz").write_bytes(b"")
    (index_dir / "meta.json").write_text(json.dumps({
        "backend": "bge",
        "model": "local-model",
        "n_chunks": 2636,
        "created_at": "2026-10-01T19:24:52",
    }), encoding="utf-8")
    python = tmp_path / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")

    result = health._mineru_health(Settings(mineru_root=tmp_path))

    assert result.status == DataStatus.available
    assert result.metadata["n_chunks"] == 2636
    assert result.metadata["llm_enabled"] is False


def test_mineru_paths_are_portable():
    environment = os.environ.copy()
    environment.pop("FIP_MINERU_ROOT", None)
    environment["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import json; from app.config import ROOT_DIR, Settings; "
            "print(json.dumps({'root': str(Settings().mineru_root), "
            "'expected': str(ROOT_DIR.parent / 'mineru'), "
            "'python_parts': list(Settings(mineru_root=ROOT_DIR / 'example').mineru_python.parts[-3:])}))",
        ],
        cwd=ROOT_DIR,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["root"] == payload["expected"]
    relative_python = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    assert payload["python_parts"] == [".venv", *relative_python.split("/")]

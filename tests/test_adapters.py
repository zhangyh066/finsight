import json

import httpx
import pytest

from app.adapters.efdw_client import EFDWAdapter
from app.adapters.errors import AdapterError
from app.adapters.fincuge_client import FinCUGEAdapter
from app.adapters.mineru_client import MinerUAdapter


def test_efdw_uses_only_fixed_read_paths():
    requests = []

    def handler(request):
        requests.append(request)
        if request.url.path == "/api/resolve":
            assert request.method == "POST"
            return httpx.Response(200, json=[{"stkcd": "300750", "match_type": "Current Exact Match"}])
        if request.url.path == "/api/company/300750":
            return httpx.Response(200, json={"stkcd": "300750", "panel": []})
        return httpx.Response(404)

    adapter = EFDWAdapter("http://efdw", transport=httpx.MockTransport(handler))
    assert adapter.resolve_name("宁德时代")["stkcd"] == "300750"
    assert adapter.get_company("300750")["stkcd"] == "300750"
    assert [(request.method, request.url.path) for request in requests] == [
        ("POST", "/api/resolve"),
        ("GET", "/api/company/300750"),
    ]


def test_efdw_rejects_non_six_digit_code_without_http_call():
    adapter = EFDWAdapter("http://efdw", transport=httpx.MockTransport(lambda request: httpx.Response(500)))
    with pytest.raises(AdapterError, match="六位数字"):
        adapter.get_company("../../api/import")


def inference_result(task):
    return {
        "status": "completed",
        "task": task,
        "answer": "积极" if task == "emotion" else "公司",
        "raw": "raw",
        "confidence": 0.9,
        "decision": "auto",
        "decision_reason": "high_confidence",
        "schema_valid": True,
        "request_id": f"request-{task}",
    }


def test_fincuge_runs_three_real_tasks_serially_without_deadlock():
    paths = []

    def handler(request):
        paths.append(request.url.path)
        task = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=inference_result(task))

    adapter = FinCUGEAdapter("http://fincuge", transport=httpx.MockTransport(handler))
    result = adapter.analyze("有明确来源的新闻正文")

    assert paths == ["/api/emotion", "/api/newscat", "/api/entity"]
    assert result["entity"]["task"] == "entity"


def test_mineru_invokes_isolated_python_and_requires_llm_disabled(monkeypatch, tmp_path):
    python = tmp_path / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    captured = {}

    class Process:
        returncode = 0
        stdout = json.dumps({"documents": [], "llm_called": False})
        stderr = ""

    def run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return Process()

    monkeypatch.setattr("app.adapters.mineru_client.subprocess.run", run)
    adapter = MinerUAdapter(tmp_path, python)
    result = adapter.search("财务指标方法", top_k=3)

    assert result["llm_called"] is False
    assert captured["command"][0] == str(python)
    assert json.loads(captured["input"]) == {"query": "财务指标方法", "top_k": 3}
    assert captured["env"]["HF_HUB_OFFLINE"] == "1"
    assert captured["env"]["RAG_EMBED_BACKEND"] == "bge"
    assert "RAG_LLM_API_KEY" not in captured["env"]

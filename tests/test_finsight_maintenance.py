import json
from types import SimpleNamespace

from app.finsight.maintenance import STEPS, run_maintenance


def payload(name):
    if name == "analysis":
        return {
            "runs": [{"run_id": "run:empty", "status": "available", "requested_count": 0}],
            "analysis_stats": {
                "news_total": 253,
                "fully_analyzed_news_count": 253,
                "unanalyzed_news_count": 0,
                "partially_analyzed_news_count": 0,
                "task_success_count": 759,
                "task_error_attempt_count": 0,
            },
        }
    if name == "index":
        return {
            "build": {"status": "already_current", "n_documents": 253},
            "status": {"status": "available", "current": True, "manifest_hash": "a" * 64},
        }
    if name == "vector":
        return {"status": "available", "verification": {"top1_matches": True, "cosine_similarity": 1.0}}
    if name == "topics":
        return {"run": {"run_id": "topic:test", "status": "available", "errors": []}}
    if name == "events":
        return {"run": {"run_id": "event:test", "status": "partial", "errors": [], "new_candidate_count": 0}}
    return {
        "status": "available",
        "table_count": 16,
        "migrated_row_count": 1619,
        "skipped_tables": ["scheduler_state"],
        "runtime_backend": "mixed",
        "runtime_postgres_tables": ["scheduler_state"],
        "tables": {},
    }


def successful_runner(calls):
    def run(step):
        calls.append(step.name)
        return payload(step.name)
    return run


def test_refresh_runs_in_order_and_preserves_event_partial_boundary():
    calls = []
    report = run_maintenance(successful_runner(calls))
    assert calls == [step.name for step in STEPS]
    assert report["completed"] is True
    assert report["status"] == "partial"
    assert report["step_count"] == 6
    assert report["steps"][0]["summary"]["task_success_count"] == 759
    assert report["steps"][-1]["summary"]["skipped_tables"] == ["scheduler_state"]


def test_pending_analysis_stops_before_index():
    calls = []

    def run(step):
        calls.append(step.name)
        result = payload(step.name)
        result["analysis_stats"]["unanalyzed_news_count"] = 3
        return result

    report = run_maintenance(run)
    assert calls == ["analysis"]
    assert report["completed"] is False
    assert report["status"] == "error"
    assert report["steps"][0]["status"] == "error"
    assert "3 条未分析" in report["steps"][0]["error"]


def step_from_command(command):
    from pathlib import Path
    script = Path(command[1]).name
    return next(step.name for step in STEPS if step.script == script)


def test_process_failure_stops_and_preserves_error(monkeypatch):
    calls = []

    def run(command, **kwargs):
        name = step_from_command(command)
        calls.append(name)
        if name == "vector":
            return SimpleNamespace(returncode=2, stdout="", stderr="database unavailable")
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload(name)), stderr="")

    import app.finsight.maintenance as maintenance
    monkeypatch.setattr(maintenance.subprocess, "run", run)
    report = run_maintenance()
    assert calls == ["analysis", "index", "vector"]
    assert report["completed"] is False
    assert report["status"] == "error"
    assert "database unavailable" in report["steps"][-1]["error"]


def test_stale_index_blocks_vector_migration():
    calls = []

    def run(step):
        calls.append(step.name)
        result = payload(step.name)
        if step.name == "index":
            result["status"]["current"] = False
        return result

    report = run_maintenance(run)
    assert calls == ["analysis", "index"]
    assert report["completed"] is False
    assert "不是当前版本" in report["steps"][-1]["error"]


def test_invalid_json_is_not_accepted_as_success(monkeypatch):
    calls = []

    def run(command, **kwargs):
        name = step_from_command(command)
        calls.append(name)
        if name == "topics":
            return SimpleNamespace(returncode=0, stdout="not-json", stderr="")
        return SimpleNamespace(returncode=0, stdout=json.dumps(payload(name)), stderr="")

    import app.finsight.maintenance as maintenance
    monkeypatch.setattr(maintenance.subprocess, "run", run)
    report = run_maintenance()
    assert calls == ["analysis", "index", "vector", "topics"]
    assert report["completed"] is False
    assert "有效 JSON" in report["steps"][-1]["error"]

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.adapters.errors import AdapterError
from app.finsight.analysis import FinSightAnalysisService, run_all_pending
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from scripts.finsight_evaluation_export import build_annotation_record, write_protected


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


def make_news(url="https://www.stats.gov.cn/sj/zxfb/202611/t1.html", title="标题", content="正文"):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title><link>{url}</link>
    <pubDate>2026-11-24 09:30:00</pubDate><description>{content}</description>
    <docId>doc-1</docId></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


class FakeAnalyzer:
    def __init__(self):
        self.calls = []
        self.fail_on = set()
        self.overrides = {}

    def infer(self, task, text, event_type="无"):
        self.calls.append((task, text, event_type))
        if task in self.fail_on:
            raise AdapterError("FinCUGE", "unavailable", "fixture outage")
        result = {
            "status": "completed",
            "task": task,
            "answer": {"emotion": "中性", "newscat": "经济", "entity": "国家统计局"}[task],
            "confidence": 0.8,
            "decision": "hint",
            "decision_reason": "fixture",
            "schema_valid": True,
            "request_id": f"fixture-{task}-{len(self.calls)}",
            "adapter_version": "fixture-version",
            "prompt_version": "fixture-prompt",
            "flags": [],
            "probs": {"中性": 0.8} if task == "emotion" else None,
            "wall_ms": 10,
        }
        result.update(self.overrides.get(task, {}))
        return result


class NoFetch:
    def fetch(self, source):
        raise AssertionError("分析测试不应采集新闻")


def test_analysis_persists_raw_results_and_repeat_skips_model(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    analyzer = FakeAnalyzer()
    service = FinSightAnalysisService(store, analyzer)
    first = service.run(news_id=record.news_id)
    second = service.run(news_id=record.news_id)
    assert first.status == "available"
    assert first.task_success_count == 3
    assert first.completed_news_count == 1
    assert second.skipped_existing_count == 3
    assert second.task_success_count == 0
    assert len(analyzer.calls) == 3
    response = store.analysis_for_news(record.news_id)
    assert len(response.items) == 3
    assert all(item.raw_response["adapter_version"] == "fixture-version" for item in response.items)
    assert store.get(record.news_id).content == record.content
    stats = store.analysis_stats()
    assert stats.fully_analyzed_news_count == 1
    assert stats.fully_analyzed_by_feed == {"stats_zxfb": 1}
    assert stats.task_success_count == 3
    assert stats.macro_f1 is None
    assert stats.evaluation_status == "unlabeled"


def test_resume_only_calls_missing_tasks_and_preserves_failure_history(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    analyzer = FakeAnalyzer()
    analyzer.fail_on = {"newscat"}
    service = FinSightAnalysisService(store, analyzer)
    failed = service.run(news_id=record.news_id)
    assert failed.status == "partial"
    assert failed.task_success_count == 1
    assert failed.task_error_count == 1
    assert [call[0] for call in analyzer.calls] == ["emotion", "newscat"]
    analyzer.fail_on = set()
    resumed = service.run(news_id=record.news_id)
    assert resumed.status == "available"
    assert resumed.task_success_count == 2
    assert resumed.skipped_existing_count == 1
    assert [call[0] for call in analyzer.calls] == ["emotion", "newscat", "newscat", "entity"]
    response = store.analysis_for_news(record.news_id)
    assert len(response.items) == 3
    assert response.history_count == 1
    assert store.analysis_stats().task_error_attempt_count == 1


def test_failure_stops_batch_and_leaves_remaining_news_pending(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    first = make_news(url="https://www.stats.gov.cn/a", title="较新")
    second = make_news(url="https://www.stats.gov.cn/b", title="较旧")
    store.upsert(first)
    store.upsert(second.model_copy(update={"published_at": second.published_at.replace(day=1)}))
    analyzer = FakeAnalyzer()
    analyzer.fail_on = {"emotion"}
    run = FinSightAnalysisService(store, analyzer).run(limit=2)
    assert run.status == "error"
    assert run.requested_count == 2
    assert run.processed_count == 1
    assert run.pending_news_count == 1
    assert run.task_error_count == 1
    assert len(analyzer.calls) == 1
    assert len(store.list_pending(None, 10)) == 2


def test_pending_selection_excludes_complete_and_metadata_only_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    complete = make_news(url="https://www.stats.gov.cn/complete")
    pending = make_news(url="https://www.stats.gov.cn/pending")
    metadata = make_news(url="https://www.stats.gov.cn/metadata", content="")
    for record in (complete, pending, metadata):
        store.upsert(record)
    FinSightAnalysisService(store, FakeAnalyzer()).run(news_id=complete.news_id)
    remaining = store.list_pending(None, 10)
    assert [record.news_id for record in remaining] == [pending.news_id]


def test_analysis_api_executes_real_route_with_fake_analyzer(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    analyzer = FakeAnalyzer()
    app = FastAPI()
    app.include_router(create_finsight_router(store, NoFetch(), analyzer))
    client = TestClient(app)
    response = client.post("/api/finsight/analysis/run", json={"news_id": record.news_id})
    assert response.status_code == 200
    assert response.json()["status"] == "available"
    detail = client.get(f"/api/finsight/news/{record.news_id}/analysis")
    assert detail.status_code == 200
    assert len(detail.json()["items"]) == 3
    stats = client.get("/api/finsight/analysis/stats").json()
    assert stats["fully_analyzed_news_count"] == 1
    assert stats["macro_f1"] is None
    runs = client.get("/api/finsight/analysis/runs").json()
    assert len(runs) == 1


def test_analysis_api_requires_analyzer_and_valid_ids(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    app = FastAPI()
    app.include_router(create_finsight_router(store, NoFetch()))
    client = TestClient(app)
    assert client.post("/api/finsight/analysis/run", json={}).status_code == 503
    app_with_analyzer = FastAPI()
    app_with_analyzer.include_router(create_finsight_router(store, NoFetch(), FakeAnalyzer()))
    client = TestClient(app_with_analyzer)
    assert client.post(
        "/api/finsight/analysis/run",
        json={"news_id": "news:000000000000000000000000"},
    ).status_code == 404
    assert client.post("/api/finsight/analysis/run", json={"feed_id": "unknown"}).status_code == 404


def test_title_emotion_works_without_body_and_is_versioned_by_title(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news(content="").model_copy(update={"title": "企业完成合作备案"})
    store.upsert(record)
    analyzer = FakeAnalyzer()
    analyzer.overrides["emotion"] = {"answer": "积极"}
    service = FinSightAnalysisService(store, analyzer)
    first = service.run(news_id=record.news_id, tasks=("emotion",), input_mode="title")
    second = service.run(news_id=record.news_id, tasks=("emotion",), input_mode="title")
    assert first.status == "available"
    assert second.skipped_existing_count == 1
    assert analyzer.calls == [("emotion", "企业完成合作备案", "无")]
    current = store.current_analysis("emotion")
    assert len(current) == 1
    assert current[0].input_scope == "title"
    changed = record.model_copy(update={"title": "企业合作备案被终止"})
    store.upsert(changed)
    third = service.run(news_id=record.news_id, tasks=("emotion",), input_mode="title")
    assert third.task_success_count == 1
    assert analyzer.calls[-1][1] == "企业合作备案被终止"
    assert store.current_analysis("emotion")[0].answer == "积极"
    assert store.analysis_for_news(record.news_id).history_count == 1


def test_empty_pending_batch_does_not_call_model(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    analyzer = FakeAnalyzer()
    run = FinSightAnalysisService(store, analyzer).run()
    assert run.status == "available"
    assert run.requested_count == 0
    assert run.task_success_count == 0
    assert analyzer.calls == []


def test_error_result_contains_adapter_error_and_does_not_change_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    analyzer = FakeAnalyzer()
    analyzer.fail_on = {"emotion"}
    run = FinSightAnalysisService(store, analyzer).run(news_id=record.news_id)
    assert run.status == "error"
    response = store.analysis_for_news(record.news_id)
    assert len(response.items) == 1
    assert response.items[0].status == "error"
    assert response.items[0].raw_response["code"] == "unavailable"
    assert store.get(record.news_id).content == record.content


def test_annotation_seed_keeps_labels_empty_and_protects_review_changes(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    FinSightAnalysisService(store, FakeAnalyzer()).run(news_id=record.news_id)
    results = store.analysis_for_news(record.news_id).items
    annotation = build_annotation_record(record, results)
    assert annotation["model_outputs"]["emotion"]["answer"] == "中性"
    assert annotation["human_labels"]["emotion"]["label"] is None
    assert annotation["human_labels"]["newscat"]["label"] is None
    assert annotation["human_labels"]["entity"]["text"] is None
    assert annotation["review"]["status"] == "unlabeled"
    path = tmp_path / "annotations.jsonl"
    assert write_protected(path, "original\n") == "created"
    assert write_protected(path, "original\n") == "already_current"
    with pytest.raises(FileExistsError, match="拒绝覆盖"):
        write_protected(path, "human edit\n")
    assert path.read_text(encoding="utf-8") == "original\n"


def test_all_pending_runs_until_empty_with_bounded_batches(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    for index in range(25):
        store.upsert(make_news(url=f"https://www.stats.gov.cn/news/{index}"))
    analyzer = FakeAnalyzer()
    runs, stopped = run_all_pending(
        FinSightAnalysisService(store, analyzer),
        chunk_size=20,
        max_batches=4,
    )
    assert not stopped
    assert [run.requested_count for run in runs] == [20, 5, 0]
    assert len(analyzer.calls) == 75
    assert store.analysis_stats().fully_analyzed_news_count == 25


def test_all_pending_stops_on_failure_or_batch_limit(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    for index in range(3):
        store.upsert(make_news(url=f"https://www.stats.gov.cn/news/{index}"))
    analyzer = FakeAnalyzer()
    analyzer.fail_on = {"emotion"}
    runs, stopped = run_all_pending(
        FinSightAnalysisService(store, analyzer),
        chunk_size=2,
        max_batches=3,
    )
    assert stopped
    assert len(runs) == 1
    assert runs[0].status == "error"
    assert len(analyzer.calls) == 1
    analyzer.fail_on = set()
    runs, stopped = run_all_pending(
        FinSightAnalysisService(store, analyzer),
        chunk_size=1,
        max_batches=1,
    )
    assert stopped
    assert len(runs) == 1
    assert store.analysis_stats().fully_analyzed_news_count == 1


@pytest.mark.parametrize("override", [{"confidence": "not-a-number"}, {"decision": "certain"}])
def test_invalid_model_payload_is_saved_as_error_not_success(tmp_path, override):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    analyzer = FakeAnalyzer()
    analyzer.overrides["emotion"] = override
    run = FinSightAnalysisService(store, analyzer).run(news_id=record.news_id)
    assert run.status == "error"
    assert run.task_success_count == 0
    response = store.analysis_for_news(record.news_id)
    assert len(response.items) == 1
    assert response.items[0].status == "error"
    assert response.items[0].raw_response["code"] == "invalid_response"
    assert store.get(record.news_id).content == record.content


def test_one_hundred_research_titles_only_call_emotion(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    records = [make_news(url=f"https://www.stats.gov.cn/title/{index}", title=f"企业新闻标题{index}") for index in range(100)]
    for record in records:
        store.upsert(record)
    analyzer = FakeAnalyzer()
    run = FinSightAnalysisService(store, analyzer).run(
        news_ids=[record.news_id for record in records],
        limit=100,
        tasks=("emotion",),
        input_mode="title",
    )
    assert run.status == "available"
    assert run.completed_news_count == 100
    assert run.task_success_count == 100
    assert len(analyzer.calls) == 100
    assert all(task == "emotion" for task, _, _ in analyzer.calls)
    assert {text for _, text, _ in analyzer.calls} == {record.title for record in records}
    assert all(text != record.content for (_, text, _), record in zip(analyzer.calls, records))

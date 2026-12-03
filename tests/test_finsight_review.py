from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.finsight.evaluation_service import EvaluationError, FinSightEvaluationService
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.models import AnalysisResult, EvaluationReviewRequest
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)
ANSWERS = {"emotion": "积极", "newscat": "行业", "entity": "国家统计局"}


def make_news(content="国家统计局发布真实测试文本"):
    payload = f"""<rss version="2.0"><channel><item><title>人工评估测试标题</title>
    <link>https://www.stats.gov.cn/evaluation</link><pubDate>2026-11-24 09:30:00</pubDate>
    <description><![CDATA[{content}]]></description></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


def save_analysis(store, record, suffix="current"):
    for index, (task, answer) in enumerate(ANSWERS.items()):
        store.save_analysis(AnalysisResult(
            analysis_id=f"analysis:{suffix}:{task}",
            news_id=record.news_id,
            task=task,
            status="completed",
            answer=answer,
            decision="hint",
            request_id=f"request:{suffix}:{task}",
            raw_response={"answer": answer},
            input_hash=record.content_hash,
            retrieved_at=NOW + timedelta(seconds=index),
        ))


def prepare(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_news()
    store.upsert(record)
    save_analysis(store, record)
    service = FinSightEvaluationService(
        store, EvaluationRepository(tmp_path / "evaluation.db"),
    )
    return service, store, record


def request(record, **changes):
    values = {
        "news_id": record.news_id,
        "content_hash": record.content_hash,
        "status": "reviewed",
        "reviewer": "human_reviewer_a",
        "human_labels": {
            "emotion": {"label": "消极"},
            "newscat": {"label": "经济"},
            "entity": {"text": "国家统计局", "entity_type": "organization"},
        },
    }
    values.update(changes)
    return EvaluationReviewRequest(**values)


def test_unlabeled_queue_and_metrics_never_copy_model_predictions_to_gold(tmp_path):
    service, store, record = prepare(tmp_path)
    queue = service.queue()
    assert queue.total == 1
    assert queue.reviewed_count == 0
    assert queue.items[0].model_outputs["emotion"]["answer"] == "积极"
    assert queue.items[0].human_labels.emotion.label is None
    assert queue.items[0].review.status == "unlabeled"
    metrics = service.metrics()
    assert metrics.evaluation_status == "unlabeled"
    assert metrics.emotion["macro_f1"] is None
    assert metrics.newscat["accuracy"] is None
    assert metrics.entity["strict_match_accuracy"] is None
    assert metrics.review_coverage["evaluated_by_task"] == {
        "emotion": 0, "newscat": 0, "entity": 0,
    }


def test_human_review_is_independent_and_computes_real_metrics(tmp_path):
    service, _, record = prepare(tmp_path)
    response = service.review(request(record))
    assert response.status == "reviewed"
    assert response.history_count == 1
    assert response.record.review.reviewer == "human_reviewer_a"
    assert response.record.review.reviewed_at is not None
    assert response.record.human_labels.emotion.label == "消极"
    assert response.record.model_outputs["emotion"]["answer"] == "积极"
    metrics = service.metrics()
    assert metrics.evaluation_status == "available"
    assert metrics.emotion["evaluated_count"] == 1
    assert metrics.emotion["accuracy"] == 0
    assert metrics.newscat["accuracy"] == 0
    assert metrics.entity["strict_match_accuracy"] == 1
    assert metrics.entity["prediction_in_source_rate"] == 1
    assert metrics.review_coverage["reviewed_record_count"] == 1


def test_review_revisions_preserve_history_and_only_latest_is_current(tmp_path):
    service, _, record = prepare(tmp_path)
    service.review(request(record))
    changed = request(record)
    changed.human_labels.emotion.label = "积极"
    second = service.review(changed)
    assert second.history_count == 2
    history = service.history(record.news_id)
    assert len(history) == 2
    assert history[0].human_labels.emotion.label == "消极"
    assert history[1].human_labels.emotion.label == "积极"
    assert service.queue().items[0].history_count == 2
    assert service.metrics().emotion["accuracy"] == 1


def test_adjudicated_review_requires_adjudicated_revision(tmp_path):
    service, _, record = prepare(tmp_path)
    service.review(request(record, status="adjudicated"))
    with pytest.raises(EvaluationError) as error:
        service.review(request(record, status="reviewed"))
    assert error.value.code == "already_adjudicated"
    revised = service.review(request(record, status="adjudicated"))
    assert revised.history_count == 2
    assert len(service.history(record.news_id)) == 2


def test_stale_request_and_changed_content_cannot_use_old_labels(tmp_path):
    service, store, record = prepare(tmp_path)
    wrong = request(record, content_hash="0" * 64)
    with pytest.raises(EvaluationError) as error:
        service.review(wrong)
    assert error.value.code == "stale_content"
    service.review(request(record))
    from app.services.deduplication import content_fingerprint
    updated = record.model_copy(update={
        "content": "国家统计局发布已经变化的新文本",
        "content_hash": content_fingerprint("国家统计局发布已经变化的新文本"),
        "collected_at": NOW + timedelta(hours=1),
    })
    store.upsert(updated)
    save_analysis(store, updated, suffix="updated")
    queue = service.queue()
    assert queue.stale_review_count == 1
    assert queue.items[0].review.status == "stale"
    assert queue.items[0].human_labels.emotion.label is None
    assert service.metrics().evaluation_status == "unlabeled"


def test_needs_review_is_explicit_and_excluded_from_metrics(tmp_path):
    service, _, record = prepare(tmp_path)
    response = service.review(request(
        record,
        status="needs_review",
        review_notes="摘要信息不足，无法可靠判断",
        human_labels={},
    ))
    assert response.status == "needs_review"
    assert service.queue().needs_review_count == 1
    assert service.metrics().evaluation_status == "unlabeled"
    assert service.metrics().emotion["evaluated_count"] == 0


@pytest.mark.parametrize("changes", [
    {"reviewer": "FinCUGE"},
    {"human_labels": {}},
    {"status": "needs_review", "human_labels": {}, "review_notes": None},
    {"model_outputs": {"emotion": {"answer": "消极"}}},
])
def test_invalid_or_automated_review_is_rejected(tmp_path, changes):
    _, _, record = prepare(tmp_path)
    with pytest.raises(ValidationError):
        request(record, **changes)


def test_entity_label_requires_consistent_text_and_type(tmp_path):
    _, _, record = prepare(tmp_path)
    with pytest.raises(ValidationError, match="entity_type"):
        request(record, human_labels={
            "entity": {"text": "国家统计局", "entity_type": "none"},
        })


def test_evaluation_api_review_history_metrics_and_analysis_status(tmp_path):
    service, store, record = prepare(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(store, None, evaluation=service))
    client = TestClient(app)
    assert client.get("/api/finsight/evaluation/queue").status_code == 200
    payload = request(record).model_dump(mode="json")
    response = client.post("/api/finsight/evaluation/review", json=payload)
    assert response.status_code == 200
    assert response.json()["record"]["review"]["reviewer"] == "human_reviewer_a"
    assert client.get("/api/finsight/evaluation/history/" + record.news_id).json()["total"] == 1
    metrics = client.get("/api/finsight/evaluation/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["emotion"]["accuracy"] == 0
    analysis = client.get("/api/finsight/analysis/stats").json()
    assert analysis["evaluation_status"] == "available"
    assert analysis["macro_f1"] is None
    conflict = dict(payload)
    conflict["content_hash"] = "0" * 64
    assert client.post("/api/finsight/evaluation/review", json=conflict).status_code == 409
    missing = dict(payload)
    missing["news_id"] = "news:000000000000000000000000"
    assert client.post("/api/finsight/evaluation/review", json=missing).status_code == 404

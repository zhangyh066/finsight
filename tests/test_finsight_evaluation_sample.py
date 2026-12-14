from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.evaluation_service import FinSightEvaluationService
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.models import AnalysisResult, EvaluationReviewRequest, EvaluationSampleRequest
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)
FEEDS = ["stats_zxfb", "chinanews_finance", "cninfo_disclosure"]


def prepare(tmp_path, count=6):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    records = []
    for index in range(count):
        content = f"国家统计局发布第{index}项数据。" * (index % 3 + 1) * 15
        payload = f"""<rss version="2.0"><channel><item><title>分层盲审样本{index}</title>
        <link>https://www.stats.gov.cn/evaluation/{index}</link><pubDate>2026-11-24 09:30:00</pubDate>
        <description>{content}</description></item></channel></rss>""".encode()
        parsed, errors, _ = parse_feed(payload, SOURCES[0], NOW)
        assert not errors
        record = parsed[0].model_copy(update={"feed_id": FEEDS[index % len(FEEDS)]})
        store.upsert(record)
        for task_index, (task, answer) in enumerate({
            "emotion": "中性", "newscat": "经济", "entity": "国家统计局",
        }.items()):
            store.save_analysis(AnalysisResult(
                analysis_id=f"analysis:{index}:{task}",
                news_id=record.news_id,
                task=task,
                status="completed",
                answer=answer,
                decision="hint",
                request_id=f"request:{index}:{task}",
                raw_response={"answer": answer},
                input_hash=record.content_hash,
                retrieved_at=NOW + timedelta(seconds=task_index),
            ))
        records.append(record)
    service = FinSightEvaluationService(store, EvaluationRepository(tmp_path / "evaluation.db"))
    return service, store, records


def review(record):
    return EvaluationReviewRequest(
        news_id=record.news_id,
        content_hash=record.content_hash,
        status="reviewed",
        reviewer="human_reviewer_a",
        review_notes="仅根据当前真实摘要独立复核",
        human_labels={
            "emotion": {"label": "中性"},
            "newscat": {"label": "经济"},
            "entity": {"text": "国家统计局", "entity_type": "organization"},
        },
    )


def test_sample_is_deterministic_stratified_and_blind(tmp_path):
    service, _, _ = prepare(tmp_path)
    request = EvaluationSampleRequest(target_count=6, seed="fixed-sample")
    first = service.create_sample(request)
    second = service.create_sample(request)
    assert first.sample_id == second.sample_id
    assert len(first.items) == 6
    assert {item.feed_id for item in first.items} == set(FEEDS)
    assert all(item.model_outputs == {} for item in first.items)
    assert all(item.human_labels.emotion.label is None for item in first.items)
    assert first.reviewed_count == 0
    assert service.get_sample(first.sample_id).items == first.items


def test_sample_reveals_model_only_after_real_review_and_computes_metrics(tmp_path):
    service, _, records = prepare(tmp_path)
    sample = service.create_sample(EvaluationSampleRequest(target_count=6, seed="fixed-sample"))
    by_id = {record.news_id: record for record in records}
    service.review(review(by_id[sample.items[0].news_id]))
    updated = service.get_sample(sample.sample_id)
    assert updated.reviewed_count == 1
    reviewed = next(item for item in updated.items if item.news_id == sample.items[0].news_id)
    assert reviewed.model_outputs["emotion"]["answer"] == "中性"
    assert reviewed.human_labels.emotion.label == "中性"
    assert service.metrics().emotion["evaluated_count"] == 1
    for item in sample.items[1:]:
        service.review(review(by_id[item.news_id]))
    completed = service.get_sample(sample.sample_id)
    assert completed.status == "completed"
    assert completed.reviewed_count == 6
    assert service.metrics().emotion["evaluated_count"] == 6


def test_sample_shortage_is_explicit_not_backfilled_with_reviewed_or_fake_records(tmp_path):
    service, _, _ = prepare(tmp_path, count=3)
    sample = service.create_sample(EvaluationSampleRequest(target_count=30))
    assert sample.status == "partial"
    assert len(sample.items) == 3
    assert sample.reviewed_count == 0
    assert any("少于目标 30 条" in item for item in sample.limitations)


def test_sample_api_keeps_model_hidden_and_returns_real_progress(tmp_path):
    service, store, records = prepare(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), evaluation=service))
    client = TestClient(app)
    response = client.post("/api/finsight/evaluation/samples", json={"target_count": 6, "seed": "fixed-sample"})
    assert response.status_code == 200
    sample = response.json()
    assert all(item["model_outputs"] == {} for item in sample["items"])
    first = next(record for record in records if record.news_id == sample["items"][0]["news_id"])
    reviewed = client.post("/api/finsight/evaluation/review", json=review(first).model_dump(mode="json"))
    assert reviewed.status_code == 200
    restored = client.get(f"/api/finsight/evaluation/samples/{sample['sample_id']}")
    assert restored.status_code == 200
    assert restored.json()["reviewed_count"] == 1
    assert restored.json()["items"][0]["model_outputs"]["emotion"]["answer"] == "中性"
    assert client.get("/api/finsight/evaluation/samples/eval:000000000000000000000000").status_code == 404

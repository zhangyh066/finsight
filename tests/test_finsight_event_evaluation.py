from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.event_evaluation import build_event_evaluation
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import EventCandidate
from app.finsight.router import create_finsight_router
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


def candidate(status, index=0):
    return EventCandidate(
        candidate_id=f"candidate:{index:024x}",
        left_news_id="news:000000000000000000000001",
        right_news_id="news:000000000000000000000002",
        left_title="左侧",
        right_title="右侧",
        left_url="https://www.stats.gov.cn/left",
        right_url="https://www.stats.gov.cn/right",
        left_feed_id="stats_zxfb",
        right_feed_id="stats_zxfb",
        left_published_at=NOW,
        right_published_at=NOW,
        status=status,
        semantic_score=0.9,
        title_similarity=0.8,
        time_distance_days=0,
        shared_terms=[],
        entity_signal="same_model_entity",
        conflict_reasons=[],
        evidence=[],
        match_version="event-candidate-v1",
        detected_at=NOW,
    )


def candidates(confirmed, rejected, pending=0):
    result = [candidate("confirmed", index) for index in range(confirmed)]
    result += [candidate("rejected", confirmed + index) for index in range(rejected)]
    result += [candidate("needs_review", confirmed + rejected + index) for index in range(pending)]
    return result


def test_empty_candidate_evaluation_is_unlabeled():
    report = build_event_evaluation([])
    assert report.status == "unlabeled"
    assert report.candidate_total == 0
    assert report.review_coverage is None
    assert report.observed_acceptance_rate is None
    assert report.candidate_precision is None
    assert report.event_cluster_precision is None


def test_one_confirmed_candidate_does_not_become_clustering_accuracy():
    report = build_event_evaluation(candidates(1, 0, 2))
    assert report.status == "insufficient"
    assert report.reviewed_candidate_count == 1
    assert report.pending_candidate_count == 2
    assert report.review_coverage == pytest.approx(1 / 3)
    assert report.observed_acceptance_rate == 1
    assert report.candidate_precision is None
    assert report.candidate_precision_wilson_95 is None
    assert report.event_cluster_precision is None
    assert report.event_cluster_recall is None


def test_thirty_reviewed_candidates_compute_pair_precision_only():
    report = build_event_evaluation(candidates(15, 15, 70))
    assert report.status == "partial"
    assert report.reviewed_candidate_count == 30
    assert report.observed_acceptance_rate == 0.5
    assert report.candidate_precision == 0.5
    assert report.candidate_precision_wilson_95 is not None
    assert report.event_cluster_precision is None
    assert report.event_cluster_recall is None


def test_evaluation_api_is_not_interpreted_as_event_detail(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    service = FinSightEventService(EventRepository(store), tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(store, None, events=service))
    response = TestClient(app).get("/api/finsight/events/evaluation")
    assert response.status_code == 200
    assert response.json()["status"] == "unlabeled"
    assert response.json()["candidate_total"] == 0

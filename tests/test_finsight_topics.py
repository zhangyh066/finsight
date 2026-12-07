from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import EventCandidate
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import TopicRepository
from app.finsight.topics import FinSightTopicService, extract_topics
from app.services.deduplication import content_fingerprint


NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)


def make_news(name, title, content, published="2026-11-27 09:30:00"):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title>
    <link>https://www.stats.gov.cn/{name}</link><pubDate>{published}</pubDate>
    <description>{content}</description><docId>{name}</docId></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


def make_service(tmp_path, records):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    for record in records:
        store.upsert(record)
    events = FinSightEventService(EventRepository(store), tmp_path)
    repository = TopicRepository(store, TOPIC_DEFINITIONS)
    return FinSightTopicService(repository, events)


def records_fixture():
    return [
        make_news("ai", "AI 落地", "人工智能与算力基础设施。"),
        make_news("noise", "CABIA 与 AIT", "CPI 数据保持平稳。"),
        make_news("gpu", "国产 GPU 与国产 AI 芯片", "半导体产业持续发展。"),
        make_news("market", "公司回购增持", "货币政策与再贷款。"),
        make_news("old", "早期人工智能", "早期人工智能应用。", published="2026-11-20 09:30:00"),
    ]


def test_alias_boundaries_spans_and_multiple_topics():
    records = records_fixture()
    ai = {assignment.topic_id: assignment for assignment in extract_topics(records[0])}
    assert ai["artificial_intelligence"].matched_alias == "AI"
    assert ai["artificial_intelligence"].match_field == "title"
    assert ai["artificial_intelligence"].start_offset == 0
    assert ai["artificial_intelligence"].end_offset == 2
    noise_topics = {assignment.topic_id for assignment in extract_topics(records[1])}
    assert "artificial_intelligence" not in noise_topics
    assert "macro_economy" in noise_topics
    gpu_topics = {assignment.topic_id for assignment in extract_topics(records[2])}
    assert {"artificial_intelligence", "semiconductor"} <= gpu_topics


def test_build_is_idempotent_and_trend_counts_distinct_news(tmp_path):
    records = records_fixture()
    service = make_service(tmp_path, records)
    first = service.build(records)
    second = service.build(records)
    assert first.new_assignment_count > 0
    assert second.new_assignment_count == 0
    assert second.existing_assignment_count == first.new_assignment_count
    ai = service.detail("artificial_intelligence")
    assert ai.topic.news_count == 3
    assert ai.topic.event_count == 0
    assert len(ai.news) == 3
    assert all(item.matched_alias for item in ai.news)
    trend = {point.date: point.news_count for point in ai.trend}
    assert trend == {"2026-11-20": 1, "2026-11-27": 2}


def test_topic_build_falls_back_per_record_when_batch_fails(tmp_path):
    assignments = []

    class Repository:
        def save_assignments(self, items):
            raise RuntimeError("batch failed")

        def save_assignment(self, item):
            assignments.append(item)
            return False

        def start_run(self, run):
            return None

        def finish_run(self, run):
            return run

    from app.finsight.topics import extract_topics
    records = records_fixture()
    expected = sum(len(extract_topics(record)) for record in records)
    run = FinSightTopicService(Repository(), None).build(records)
    assert run.status == "available"
    assert run.new_assignment_count == 0
    assert run.existing_assignment_count == expected
    assert len(assignments) == expected
    assert run.errors == []


def test_related_events_only_from_reviewed_members(tmp_path):
    records = records_fixture()
    service = make_service(tmp_path, records)
    service.build(records)
    candidate = EventCandidate(
        candidate_id="candidate:" + "2" * 24,
        left_news_id=records[0].news_id,
        right_news_id=records[3].news_id,
        left_title=records[0].title,
        right_title=records[3].title,
        left_url=records[0].original_url,
        right_url=records[3].original_url,
        left_feed_id=records[0].feed_id,
        right_feed_id=records[3].feed_id,
        left_published_at=records[0].published_at,
        right_published_at=records[3].published_at,
        status="needs_review",
        semantic_score=0.8,
        title_similarity=0.5,
        time_distance_days=0,
        shared_terms=[],
        entity_signal="entity_missing",
        conflict_reasons=[],
        evidence=[],
        match_version="event-candidate-v1",
        detected_at=NOW,
    )
    service.events.repository.save_candidate(candidate)
    event_id = service.events.repository.review(
        candidate.candidate_id, "confirm", "测试事件", "test",
        "tester", "仅为临时数据库事件成员关系测试。",
    )
    ai = service.detail("artificial_intelligence")
    assert ai.topic.event_count == 1
    assert ai.related_events[0].event_id == event_id
    macro = service.detail("macro_economy")
    assert macro.topic.event_count == 0


def test_content_change_excludes_stale_topic_assignment(tmp_path):
    records = records_fixture()
    service = make_service(tmp_path, records)
    service.build(records)
    changed = records[0].model_copy(update={
        "title": "普通公司新闻",
        "content": "没有目标主题。",
        "content_hash": content_fingerprint("没有目标主题。"),
    })
    service.repository.news.upsert(changed)
    detail = service.detail("artificial_intelligence")
    assert all(item.news_id != records[0].news_id for item in detail.news)


def test_topic_api_build_search_detail_and_trend(tmp_path):
    records = records_fixture()
    service = make_service(tmp_path, records)
    app = FastAPI()
    app.include_router(create_finsight_router(service.repository.news, object(), events=service.events, topics=service))
    client = TestClient(app)
    assert client.post("/api/finsight/topics/build").status_code == 200
    response = client.get("/api/finsight/topics", params={"q": "人工智能"})
    assert response.status_code == 200
    assert response.json()[0]["topic_id"] == "artificial_intelligence"
    detail = client.get("/api/finsight/topics/artificial_intelligence")
    assert detail.status_code == 200
    assert detail.json()["topic"]["news_count"] == 3
    trend = client.get("/api/finsight/topics/artificial_intelligence/trend")
    assert trend.status_code == 200
    assert len(trend.json()) == 2
    assert client.get("/api/finsight/topics/not-found").status_code == 404

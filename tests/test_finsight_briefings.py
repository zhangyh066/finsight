from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.briefing_store import BriefingRepository
from app.finsight.briefings import FinSightBriefingService
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import EventCandidate
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import TopicRepository
from app.finsight.topics import FinSightTopicService


NOW = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
TODAY = "2026-11-27"


def make_news(name, title, content, published="2026-11-27 09:30:00"):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title>
    <link>https://www.chinanews.com.cn/{name}</link><pubDate>{published}</pubDate>
    <description>{content}</description><docId>{name}</docId></item></channel></rss>""".encode()
    source = SOURCES[2].model_copy(update={"allowed_item_hosts": frozenset({"www.chinanews.com.cn"})})
    records, errors, _ = parse_feed(payload, source, NOW)
    assert not errors
    return records[0]


def make_candidate(suffix, left, right, status="needs_review"):
    return EventCandidate(
        candidate_id=f"candidate:{suffix * 24}",
        left_news_id=left.news_id,
        right_news_id=right.news_id,
        left_title=left.title,
        right_title=right.title,
        left_url=left.original_url,
        right_url=right.original_url,
        left_feed_id=left.feed_id,
        right_feed_id=right.feed_id,
        left_published_at=left.published_at,
        right_published_at=right.published_at,
        status=status,
        semantic_score=0.9,
        title_similarity=0.8,
        time_distance_days=0,
        shared_terms=["工业"],
        entity_signal="same_model_entity",
        conflict_reasons=["numeric_or_unit_difference"] if status == "needs_review" else [],
        evidence=[],
        match_version="event-candidate-v1",
        detected_at=NOW,
    )


def make_service(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    records = [
        make_news("ai", "人工智能+制造专项行动", "人工智能与制造融合。"),
        make_news("policy", "货币政策与再贷款", "中国人民银行开展再贷款操作。"),
        make_news("watch", "工业利润增长", "工业利润同比增长。"),
        make_news("old", "早期人工智能", "早期人工智能应用。", published="2026-11-20 09:30:00"),
    ]
    for record in records:
        store.upsert(record)
    events = FinSightEventService(EventRepository(store), tmp_path)
    topics = FinSightTopicService(TopicRepository(store, TOPIC_DEFINITIONS), events)
    topics.build(records)
    confirmed = make_candidate("1", records[0], records[1])
    events.repository.save_candidate(confirmed)
    event_id = events.repository.review(
        confirmed.candidate_id, "confirm", "人工智能与政策测试事件", "test",
        "tester", "临时数据库事件，验证简报引用。",
    )
    watch = make_candidate("2", records[0], records[2])
    events.repository.save_candidate(watch)
    service = FinSightBriefingService(BriefingRepository(store), events, topics)
    return service, records, event_id, watch.candidate_id


def test_briefing_contains_real_sections_evidence_and_idempotent_id(tmp_path):
    service, records, event_id, _ = make_service(tmp_path)
    briefing = service.generate(TODAY, top_k=3)
    assert briefing.status == "partial"
    assert briefing.coverage.news_count == 3
    assert briefing.coverage.confirmed_event_count == 1
    assert briefing.coverage.needs_review_candidate_count == 1
    assert [section.section_id for section in briefing.sections] == [
        "events", "domain_overview", "policy_updates", "industry_news", "watch_items",
    ]
    evidence_ids = {item.evidence_id for item in briefing.evidence}
    assert f"event:{event_id}:archive" in evidence_ids
    for section in briefing.sections:
        for item in section.items:
            assert set(item.evidence_ids) <= evidence_ids
    assert any("人工智能" in item.text for item in briefing.sections[3].items)
    assert any("货币政策" in item.text for item in briefing.sections[2].items)
    assert any("待核查" in item.text for item in briefing.sections[4].items)
    repeated = service.generate(TODAY, top_k=3)
    assert repeated.briefing_id == briefing.briefing_id
    assert len(service.repository.list()) == 1


def test_missing_date_returns_missing_without_fabricated_evidence(tmp_path):
    service, _, _, _ = make_service(tmp_path)
    briefing = service.generate("2020-01-01")
    assert briefing.status == "missing"
    assert briefing.evidence == []
    assert briefing.coverage.news_count == 0
    assert all(section.status == "missing" for section in briefing.sections)
    assert all(not item.evidence_ids for section in briefing.sections for item in section.items)


def test_watch_candidates_are_filtered_by_original_date(tmp_path):
    service, records, _, _ = make_service(tmp_path)
    old_candidate = make_candidate("3", records[3], records[3])
    service.events.repository.save_candidate(old_candidate)
    briefing = service.generate(TODAY)
    watch = next(section for section in briefing.sections if section.section_id == "watch_items")
    assert len(watch.items) == 1
    assert "工业利润增长" in watch.items[0].text
    assert "早期人工智能" not in watch.items[0].text


def test_topic_registration_does_not_cascade_delete_assignments(tmp_path):
    service, _, _, _ = make_service(tmp_path)
    before = service.topics.detail("artificial_intelligence").topic.news_count
    assert before > 0
    TopicRepository(service.repository.news, TOPIC_DEFINITIONS)
    after = service.topics.detail("artificial_intelligence").topic.news_count
    assert after == before


def test_briefing_api_generate_list_and_detail(tmp_path):
    service, _, _, _ = make_service(tmp_path)
    app = FastAPI()
    app.include_router(create_finsight_router(service.repository.news, object(), briefings=service))
    client = TestClient(app)
    response = client.post("/api/finsight/briefings/generate", json={"date": TODAY, "top_k": 3})
    assert response.status_code == 200
    briefing_id = response.json()["briefing_id"]
    assert response.json()["status"] == "partial"
    detail = client.get(f"/api/finsight/briefings/{briefing_id}")
    assert detail.status_code == 200
    assert detail.json()["briefing_date"] == TODAY
    assert len(client.get("/api/finsight/briefings").json()) == 1
    assert client.get("/api/finsight/briefings/briefing:000000000000000000000000").status_code == 404
    missing = client.post("/api/finsight/briefings/generate", json={"date": "2020-01-01"})
    assert missing.json()["status"] == "missing"

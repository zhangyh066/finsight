import json
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.event_store import EventError, EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.models import AnalysisResult
from app.finsight.retrieval import BgeNewsRetrieval
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.services.deduplication import content_fingerprint


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


def make_news(name, title, content, published="2026-11-24 09:30:00", doc_id="doc-shared"):
    payload = f"""<rss version="2.0"><channel><item><title>{title}</title>
    <link>https://www.stats.gov.cn/{name}</link><pubDate>{published}</pubDate>
    <description>{content}</description><docId>{doc_id}</docId></item></channel></rss>""".encode()
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    return records[0]


def add_entity(store, record, answer):
    store.save_analysis(AnalysisResult(
        analysis_id=f"analysis-{record.news_id}",
        news_id=record.news_id,
        task="entity",
        status="completed",
        answer=answer,
        decision="hint",
        request_id=f"request-{record.news_id}",
        raw_response={"answer": answer},
        input_hash=record.content_hash,
        retrieved_at=NOW,
    ))


def write_index(root, records, vectors):
    manifest = BgeNewsRetrieval.manifest(records)
    directory = root / manifest
    directory.mkdir(parents=True)
    documents = [{
        "news_id": record.news_id,
        "title": record.title,
        "text": record.content,
        "canonical_url": record.canonical_url,
        "source_id": record.source_id,
        "feed_id": record.feed_id,
        "published_at": record.published_at.isoformat(),
        "content_scope": record.content_scope,
    } for record in records]
    (directory / "documents.jsonl").write_text(
        "".join(json.dumps(document, ensure_ascii=False) + "\n" for document in documents),
        encoding="utf-8",
    )
    matrix = np.array(vectors, dtype=np.float32)
    np.savez(directory / "vectors.npz", matrix=matrix, news_ids=np.array([r.news_id for r in records]))
    (directory / "meta.json").write_text(json.dumps({
        "manifest_hash": manifest,
        "n_documents": len(records),
        "dimensions": matrix.shape[1],
        "model_name": "fixture-bge",
        "llm_called": False,
    }), encoding="utf-8")
    (root / "current.json").write_text(json.dumps({"version": manifest}), encoding="utf-8")


def service_with_news(tmp_path, records, vectors):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    for index, record in enumerate(records):
        store.upsert(record)
        add_entity(store, record, "国家统计局")
        records[index] = store.get(record.news_id)
    root = tmp_path / "finsight_news_index"
    write_index(root, records, vectors)
    return FinSightEventService(EventRepository(store), root)


def test_detection_is_conservative_and_idempotent(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    old = make_news("old", "历史人工智能", "人工智能制造历史", published="2026-01-01 09:30:00")
    duplicate = make_news("duplicate", "重复内容", "人工智能制造政策发布")
    records = [first, second, old, duplicate]
    service = service_with_news(tmp_path, records, [[1, 0], [0.9, 0.1], [1, 0], [1, 0]])
    run = service.detect(records)
    assert run.new_candidate_count == 1
    assert run.duplicate_pair_count >= 1
    assert run.time_excluded_pair_count >= 1
    assert service.repository.list_events() == []
    second_run = service.detect(records)
    assert second_run.new_candidate_count == 0
    assert second_run.existing_candidate_count == 1


def test_conflicts_create_needs_review_not_confirmed_event(tmp_path):
    first = make_news("a", "人工智能政策", "人工智能投资 100 亿元", doc_id="doc-a")
    second = make_news("b", "人工智能政策进展", "人工智能投资 200 亿元", doc_id="doc-b")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.95, 0.05]])
    service.news.current_analysis("entity")
    entity = service.news.current_analysis("entity")[1]
    entity = entity.model_copy(update={
        "answer": "不同主体",
        "analysis_id": "different-entity-analysis",
        "request_id": "different-entity-request",
        "retrieved_at": NOW + timedelta(seconds=1),
    })
    service.news.save_analysis(entity)
    run = service.detect([first, second])
    assert run.new_candidate_count == 1
    candidate = service.repository.list_candidates()[0]
    assert candidate.status == "needs_review"
    assert "numeric_or_unit_difference" in candidate.conflict_reasons
    assert "different_revision_markers" in candidate.conflict_reasons
    assert "different_source_document_id" in candidate.conflict_reasons
    assert "different_model_entities" in candidate.conflict_reasons
    assert service.repository.list_events() == []


def test_confirm_creates_stable_event_and_timeline(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.9, 0.1]])
    service.detect([first, second])
    candidate = service.repository.list_candidates()[0]
    detail = service.review(
        candidate_id=candidate.candidate_id,
        action="confirm",
        event_title="人工智能制造政策事件",
        event_type="policy",
        reviewer="tester",
        verification_notes="两篇报道主体与政策事项一致，人工复核后关联。",
    )
    assert detail.event.event_id.startswith("event:")
    assert len(detail.members) == 2
    assert detail.revision_count == 0
    assert detail.event.event_type == "policy"
    repeated = service.review(
        candidate_id=candidate.candidate_id,
        action="confirm",
        event_title=None,
        event_type="unknown",
        reviewer="tester",
        verification_notes="重复确认保持同一事件。",
    )
    assert repeated.event.event_id == detail.event.event_id
    assert service.repository.get_candidate(candidate.candidate_id).status == "confirmed"


def test_reject_does_not_create_event_and_cannot_confirm_afterward(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.9, 0.1]])
    service.detect([first, second])
    candidate = service.repository.list_candidates()[0]
    assert service.review(
        candidate_id=candidate.candidate_id,
        action="reject",
        event_title=None,
        event_type="unknown",
        reviewer="tester",
        verification_notes="复核后认为只是主题相似，并非同一事件。",
    ) is None
    assert service.repository.list_events() == []
    with pytest.raises(EventError, match="不能再次确认"):
        service.review(
            candidate_id=candidate.candidate_id,
            action="confirm",
            event_title="不应创建",
            event_type="unknown",
            reviewer="tester",
            verification_notes="已拒绝候选不得重新确认。",
        )


def test_appending_member_keeps_event_id_and_adds_revision(tmp_path):
    records = [
        make_news("a", "人工智能政策 A", "人工智能制造政策 A"),
        make_news("b", "人工智能政策 B", "人工智能制造政策 B"),
        make_news("c", "人工智能政策 C", "人工智能制造政策 C"),
    ]
    service = service_with_news(tmp_path, records, [[1, 0], [0.95, 0.05], [0.94, 0.06]])
    service.detect(records)
    candidates = service.repository.list_candidates()
    by_pair = {(c.left_news_id, c.right_news_id): c for c in candidates}
    first_pair = tuple(sorted((records[0].news_id, records[1].news_id)))
    second_pair = tuple(sorted((records[0].news_id, records[2].news_id)))
    first = service.review(
        candidate_id=by_pair[first_pair].candidate_id,
        action="confirm", event_title="人工智能政策事件", event_type="policy",
        reviewer="tester", verification_notes="首两篇报道经复核属于同一政策事件。",
    )
    second = service.review(
        candidate_id=by_pair[second_pair].candidate_id,
        action="confirm", event_title=None, event_type="unknown",
        reviewer="tester2", verification_notes="第三篇报道经复核属于同一政策事件。",
    )
    assert second.event.event_id == first.event.event_id
    assert len(second.members) == 3
    assert second.revision_count == 1
    assert second.event.event_type == "policy"


def test_conflicting_existing_events_are_rejected(tmp_path):
    records = [
        make_news("a", "人工智能 A", "人工智能制造政策 A"),
        make_news("b", "人工智能 B", "人工智能制造政策 B"),
        make_news("c", "人工智能 C", "人工智能制造政策 C"),
        make_news("d", "人工智能 D", "人工智能制造政策 D"),
    ]
    service = service_with_news(tmp_path, records, [[1, 0], [0.95, 0.05], [0.94, 0.06], [0.93, 0.07]])
    service.detect(records)
    by_pair = {(c.left_news_id, c.right_news_id): c for c in service.repository.list_candidates()}
    for left, right in ((records[0], records[1]), (records[2], records[3])):
        pair = tuple(sorted((left.news_id, right.news_id)))
        service.review(
            candidate_id=by_pair[pair].candidate_id,
            action="confirm", event_title=f"事件 {left.news_id[-2:]}", event_type="policy",
            reviewer="tester", verification_notes="独立事件复核确认。",
        )
    conflict_pair = tuple(sorted((records[0].news_id, records[2].news_id)))
    with pytest.raises(EventError, match="不同事件"):
        service.review(
            candidate_id=by_pair[conflict_pair].candidate_id,
            action="confirm", event_title=None, event_type="unknown",
            reviewer="tester", verification_notes="不得合并两个已确认事件。",
        )


def test_event_api_detect_review_and_detail(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.9, 0.1]])
    app = FastAPI()
    app.include_router(create_finsight_router(service.news, object(), events=service))
    client = TestClient(app)
    assert client.post("/api/finsight/events/candidates/detect").status_code == 200
    candidates = client.get("/api/finsight/events/candidates").json()
    assert len(candidates) == 1
    candidate_id = candidates[0]["candidate_id"]
    invalid = client.post("/api/finsight/events/review", json={
        "candidate_id": candidate_id,
        "action": "confirm",
        "event_title": "x",
        "event_type": "policy",
        "reviewer": "tester",
        "verification_notes": "标题太短不能通过。",
    })
    assert invalid.status_code == 422
    response = client.post("/api/finsight/events/review", json={
        "candidate_id": candidate_id,
        "action": "confirm",
        "event_title": "人工智能制造政策事件",
        "event_type": "policy",
        "reviewer": "tester",
        "verification_notes": "两篇原始报道经复核属于同一政策事件。",
    })
    assert response.status_code == 200
    event_id = response.json()["event_id"]
    detail = client.get(f"/api/finsight/events/{event_id}")
    assert detail.status_code == 200
    assert len(detail.json()["members"]) == 2
    assert client.get("/api/finsight/events").status_code == 200


def test_stale_index_blocks_detection(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.9, 0.1]])
    changed = first.model_copy(update={
        "content": "改变后的正文",
        "content_hash": content_fingerprint("改变后的正文"),
    })
    service.news.upsert(changed)
    with pytest.raises(EventError) as error:
        service.detect([changed, second])
    assert error.value.code == "index_stale"


def test_event_review_rejects_automated_reviewer_without_writing(tmp_path):
    first = make_news("a", "人工智能制造政策", "人工智能制造政策发布")
    second = make_news("b", "人工智能制造新进展", "人工智能制造政策推进")
    service = service_with_news(tmp_path, [first, second], [[1, 0], [0.9, 0.1]])
    service.detect([first, second])
    candidate = service.repository.list_candidates()[0]
    app = FastAPI()
    app.include_router(create_finsight_router(service.news, object(), events=service))
    client = TestClient(app)
    response = client.post("/api/finsight/events/review", json={
        "candidate_id": candidate.candidate_id,
        "action": "confirm",
        "event_title": "不应由模型确认的事件",
        "event_type": "policy",
        "reviewer": "FinCUGE",
        "verification_notes": "模型名称不能充当实际人工评审人。",
    })
    assert response.status_code == 422
    assert service.repository.get_candidate(candidate.candidate_id).status == "needs_review"
    assert service.repository.get_candidate(candidate.candidate_id).reviewer is None
    assert service.repository.list_events() == []

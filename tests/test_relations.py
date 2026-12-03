import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.main import app
from app.schemas import (
    EventStatus,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    SourceGroupAssignment,
    SourceIndependence,
)
from app.services.deduplication import (
    assess_event_candidate,
    content_fingerprint,
    title_similarity,
)
from app.services.relations import MaterialRelationService


BASE_TIME = datetime(2026, 3, 10, 8, tzinfo=timezone.utc)


def make_record(
    suffix,
    title="宁德时代发布2025年年度报告",
    text="宁德时代2025年营收100亿元。",
    url=None,
    published_at=None,
    collected_at=None,
):
    url = url or f"https://example.com/{suffix}"
    news_id = hashlib.sha256(f"{url}|{title}|{text}".encode()).hexdigest()[:24]
    article = NewsArticle(
        news_id=news_id,
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title=title,
        text=text,
        source=f"来源-{suffix}",
        source_locator=url,
        published_at=published_at or BASE_TIME,
        url=url,
        collected_at=collected_at or BASE_TIME,
    )

    def result(task):
        return FinCUGEResult(
            task=task,
            answer="测试",
            decision="hint",
            decision_reason="test",
            request_id=f"{suffix}-{task}",
            raw_response={"request_id": f"{suffix}-{task}"},
        )

    analysis = NewsAnalysis(
        analysis_id=f"analysis-{suffix}",
        news_id=news_id,
        company_id=article.company_id,
        emotion=result("emotion"),
        news_category=result("newscat"),
        entity=result("entity"),
        source_locator="test",
    )
    return NewsRecord(article=article, analysis=analysis)


def test_content_fingerprint_normalizes_only_safe_unicode_and_whitespace():
    assert content_fingerprint("宁德时代　营收 100 亿元\n") == content_fingerprint("宁德时代 营收 100 亿元")
    assert content_fingerprint("营收100亿元") != content_fingerprint("营收200亿元")
    assert title_similarity("宁德时代发布2025年年度报告", "宁德时代发布2025年年度报告") == 1.0


def test_duplicate_of_does_not_infer_origin_and_rebuilds_by_collection_time(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first", collected_at=BASE_TIME + timedelta(days=1))
    first.article = first.article.model_copy(update={
        "source_group_id": "source_group:first",
        "source_independence": SourceIndependence.primary,
    })
    second = make_record("second", collected_at=BASE_TIME + timedelta(days=2))
    earlier = make_record("earlier", collected_at=BASE_TIME)

    store.save(first)
    store.save(second)
    assert store.get(second.article.news_id).article.duplicate_of == first.article.news_id
    assert store.get(second.article.news_id).article.source_group_id is None
    assert store.get(second.article.news_id).article.source_independence == SourceIndependence.unknown

    store.save(earlier)

    assert store.get(earlier.article.news_id).article.duplicate_of is None
    assert store.get(first.article.news_id).article.duplicate_of == earlier.article.news_id
    assert store.get(second.article.news_id).article.duplicate_of == earlier.article.news_id
    assert store.get(first.article.news_id).article.source_group_id == "source_group:first"
    assert store.get(second.article.news_id).article.source_group_id is None


def test_source_group_requires_explicit_notes_and_rejects_origin_conflicts(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first")
    second = make_record("second")
    store.save(first)
    store.save(second)
    service = MaterialRelationService(store)

    with pytest.raises(ValidationError):
        SourceGroupAssignment(
            source_group_id="source_group:shared",
            origin_publisher="首发机构",
            source_independence=SourceIndependence.unknown,
            verification_notes="缺少明确独立性",
        )

    assignment = SourceGroupAssignment(
        source_group_id="source_group:shared",
        origin_publisher="首发机构",
        source_independence=SourceIndependence.reprint,
        syndication_of="original-material-id",
        verification_notes="人工核对媒体转载声明与原始链接",
    )
    duplicate_before = store.get(first.article.news_id).article.duplicate_of
    updated = service.assign_source_group(first.article.news_id, assignment)
    assert updated.article.source_group_id == "source_group:shared"
    assert updated.article.origin_publisher == "首发机构"
    assert updated.article.duplicate_of == duplicate_before
    assert updated.article.verification_status.value == "unverified"

    with pytest.raises(AdapterError, match="首发机构不一致"):
        service.assign_source_group(second.article.news_id, assignment.model_copy(update={
            "origin_publisher": "另一机构",
        }))


def test_title_candidates_are_blocked_by_numeric_and_document_conflicts():
    same = make_record("same-a")
    similar = make_record("same-b", title="宁德时代发布2025年年度报告。")
    candidate = assess_event_candidate(same.article, similar.article)
    assert candidate.status == "candidate"

    different_number = make_record("number", text="宁德时代2025年营收200亿元。")
    conflict = assess_event_candidate(same.article, different_number.article)
    assert conflict.status == "needs_review"
    assert "正文数字或单位不一致" in conflict.reasons

    different_document = make_record("document", text=same.article.text)
    different_document.article = different_document.article.model_copy(update={"document_id": "公告-B"})
    same.article = same.article.model_copy(update={"document_id": "公告-A"})
    conflict = assess_event_candidate(same.article, different_document.article)
    assert conflict.status == "needs_review"
    assert "公告编号不同" in conflict.reasons


def test_candidate_event_does_not_set_formal_event_id(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first")
    second = make_record("second")
    store.save(first)
    store.save(second)
    service = MaterialRelationService(store)

    event = service.create_candidate_event(
        [first.article.news_id, second.article.news_id],
        "相似标题候选，等待人工核对原始公告",
    )

    assert event.status == EventStatus.candidate
    assert store.get(first.article.news_id).article.event_id is None
    assert store.get(second.article.news_id).article.event_id is None
    assert service.detect_candidates("300750")[0].status == "candidate"


def test_confirm_event_preserves_members_and_is_idempotent(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first", published_at=BASE_TIME)
    second = make_record(
        "second",
        published_at=BASE_TIME + timedelta(days=1),
        collected_at=BASE_TIME + timedelta(days=1),
    )
    second.saved_at = first.saved_at + timedelta(days=1)
    store.save(first)
    store.save(second)
    service = MaterialRelationService(store)
    ids = [first.article.news_id, second.article.news_id]

    event = service.confirm_event(ids, "人工核对为同一年度报告事件的两种报道")
    repeated = service.confirm_event(ids, "人工核对为同一年度报告事件的两种报道")

    assert event.event_id == repeated.event_id
    assert event.status == EventStatus.confirmed
    assert set(event.material_ids) == set(ids)
    assert event.first_published_at == BASE_TIME
    assert event.last_updated_at == second.saved_at
    assert store.get(first.article.news_id).article.event_id == event.event_id
    assert store.get(second.article.news_id).article.event_id == event.event_id
    assert len(service.list_events("300750")) == 1


def test_conflicting_materials_cannot_be_confirmed(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first")
    second = make_record("second", text="宁德时代2025年营收200亿元。")
    store.save(first)
    store.save(second)
    service = MaterialRelationService(store)

    with pytest.raises(AdapterError, match="不能确认事件"):
        service.confirm_event(
            [first.article.news_id, second.article.news_id],
            "尝试合并存在数字冲突的材料",
        )

    assert store.get(first.article.news_id).article.event_id is None
    assert service.list_events("300750") == []


def test_event_api_distinguishes_candidate_and_confirmed(monkeypatch, tmp_path):
    from app import main

    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("first")
    second = make_record("second")
    store.save(first)
    store.save(second)
    monkeypatch.setattr(main, "relation_service", MaterialRelationService(store))
    client = TestClient(app)
    payload = {
        "news_ids": [first.article.news_id, second.article.news_id],
        "verification_notes": "人工核对同一公告与发布日期",
    }

    candidate = client.post("/api/events/candidate", json=payload)
    confirmed = client.post("/api/events/confirm", json=payload)
    listed = client.get("/api/events", params={"stock_code": "300750", "status": "confirmed"})

    assert candidate.status_code == 200
    assert candidate.json()["status"] == "partial"
    assert candidate.json()["data"]["status"] == "candidate"
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["status"] == "confirmed"
    assert len(listed.json()["data"]) == 1
    assert "不等于其中事实已经独立证实" in confirmed.json()["limitations"][0]

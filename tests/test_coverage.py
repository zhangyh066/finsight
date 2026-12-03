import hashlib
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.main import app
from app.schemas import (
    ContentRights,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    SourceType,
)
from app.services.coverage import SourceCoverageService
from app.services.relations import MaterialRelationService


BASE_TIME = datetime(2026, 3, 10, 8, tzinfo=timezone.utc)


def make_record(
    suffix,
    text="宁德时代2025年营收100亿元。",
    source_type=SourceType.company_official,
    source_group_id="source_group:catl_official",
    days=0,
):
    url = f"https://example.com/{suffix}"
    title = f"宁德时代年度报告-{suffix}"
    article = NewsArticle(
        news_id=hashlib.sha256(f"{url}|{text}".encode()).hexdigest()[:24],
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title=title,
        text=text,
        source=f"来源-{suffix}",
        source_type=source_type,
        source_group_id=source_group_id,
        source_locator=url,
        published_at=BASE_TIME + timedelta(days=days),
        url=url,
    )

    def result(task):
        return FinCUGEResult(
            task=task,
            answer="积极" if task == "emotion" else "测试",
            decision="hint",
            decision_reason="test",
            request_id=f"{suffix}-{task}",
            raw_response={"request_id": f"{suffix}-{task}"},
        )

    return NewsRecord(
        article=article,
        analysis=NewsAnalysis(
            analysis_id=f"analysis-{suffix}",
            news_id=article.news_id,
            company_id=article.company_id,
            emotion=result("emotion"),
            news_category=result("newscat"),
            entity=result("entity"),
            source_locator="test",
        ),
    )


def test_empty_coverage_is_missing_without_scores(tmp_path):
    coverage = SourceCoverageService(SQLiteNewsStore(tmp_path / "db")).measure("300750")

    assert coverage.status.value == "missing"
    assert coverage.total_material_count == 0
    assert coverage.event_duplicate_rate is None
    assert coverage.concentration.hhi is None
    assert coverage.sentiment.sample_count == 0


def test_single_source_is_explicitly_insufficient(tmp_path, monkeypatch):
    from app import main

    store = SQLiteNewsStore(tmp_path / "db")
    record = make_record("single")
    record.article = record.article.model_copy(update={"content_rights": ContentRights.unknown})
    store.save(record)
    coverage = SourceCoverageService(store).measure("300750")

    assert coverage.valid_material_count == 1
    assert coverage.distinct_event_count == 1
    assert coverage.event_duplicate_rate == 0
    assert coverage.sample_status == "insufficient"
    assert coverage.concentration.status == "insufficient"
    assert coverage.concentration.hhi is None
    assert coverage.concentration.independent_source_group_count == 1
    assert coverage.sentiment.sample_count == 1
    assert coverage.sentiment.status == "insufficient"
    assert coverage.evidence_completeness_rate == 1
    assert coverage.time_coverage.time_span_days == 0

    monkeypatch.setattr(main, "coverage_service", SourceCoverageService(store))
    response = TestClient(app).get("/api/source-coverage/300750")
    assert response.status_code == 200
    assert response.json()["data"]["sample_status"] == "insufficient"


def test_duplicate_content_without_confirmed_event_counts_separately(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    first = make_record("first")
    second = make_record("second")
    store.save(first)
    store.save(second)

    coverage = SourceCoverageService(store).measure("300750")

    assert store.get(second.article.news_id).article.duplicate_of is not None
    assert coverage.valid_material_count == 2
    assert coverage.distinct_event_count == 2
    assert coverage.event_duplicate_rate == 0


def test_confirmed_event_and_candidate_have_different_effects(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    first = make_record("first", source_group_id="source_group:company")
    second = make_record(
        "second",
        source_type=SourceType.financial_media,
        source_group_id="source_group:media",
    )
    store.save(first)
    store.save(second)
    relations = MaterialRelationService(store)
    coverage_service = SourceCoverageService(store)

    candidate = relations.create_candidate_event(
        [first.article.news_id, second.article.news_id],
        "候选事件等待人工核对公告与报道",
    )
    candidate_coverage = coverage_service.measure("300750")
    assert candidate.status.value == "candidate"
    assert candidate_coverage.candidate_event_count == 1
    assert candidate_coverage.distinct_event_count == 2
    assert candidate_coverage.event_duplicate_rate == 0

    relations.confirm_event(
        [first.article.news_id, second.article.news_id],
        "人工核对为同一年度报告事件",
    )
    confirmed = coverage_service.measure("300750")
    assert confirmed.candidate_event_count == 0
    assert confirmed.distinct_event_count == 1
    assert confirmed.event_duplicate_rate == 0.5
    assert confirmed.concentration.multi_source_event_count == 1
    assert confirmed.concentration.independent_source_group_count == 2
    assert confirmed.concentration.unknown_independence_event_count == 0
    type_counts = {item.source_type: item.event_count for item in confirmed.source_types}
    assert type_counts[SourceType.company_official] == 1
    assert type_counts[SourceType.financial_media] == 1


def test_reprints_do_not_increase_independent_source_groups(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    records = [
        make_record("official", source_group_id="source_group:company_release"),
        make_record("reprint-a", source_group_id="source_group:company_release"),
        make_record("reprint-b", source_group_id="source_group:company_release"),
    ]
    for record in records:
        store.save(record)

    coverage = SourceCoverageService(store).measure("300750")

    assert coverage.total_material_count == 3
    assert coverage.concentration.independent_source_group_count == 1
    assert coverage.source_groups[0].material_count == 3


def test_concentration_requires_five_events_and_complete_source_groups(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    for index in range(5):
        store.save(make_record(f"event-{index}", text=f"独立事件{index}，没有相同数字。", days=index))

    coverage = SourceCoverageService(store).measure("300750")
    assert coverage.distinct_event_count == 5
    assert coverage.concentration.status == "diagnostic_only"
    assert coverage.concentration.hhi == 1
    assert coverage.concentration.max_source_group_share == 1

    store.save(make_record("unknown-group", text="另一事件", source_group_id=None, days=5))
    incomplete = SourceCoverageService(store).measure("300750")
    assert incomplete.concentration.status == "insufficient"
    assert incomplete.concentration.hhi is None
    assert incomplete.concentration.unknown_source_group_material_count == 1


def test_invalid_materials_and_unverified_event_links_are_visible(tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    record = make_record("event-link")
    record.article = record.article.model_copy(update={"event_id": "event:not-confirmed"})
    store.save(record)
    coverage = SourceCoverageService(store).measure("300750")

    assert coverage.unverified_event_link_count == 1
    assert coverage.distinct_event_count == 1

    invalid = make_record("invalid")
    invalid.article = invalid.article.model_copy(update={"publisher": ""})
    _, invalid_rows = SourceCoverageService._partition_valid([invalid])
    assert invalid_rows[0].missing_fields == ["publisher"]

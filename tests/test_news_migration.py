import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.schemas import (
    ContentRights,
    ContentScope,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsInput,
    NewsRecord,
    SourceIndependence,
    SourceType,
    VerificationStatus,
)
from app.services.news import NewsService
from app.services.news_migration import VERIFIED_CATL_URL, migrate_jsonl


def make_record(suffix="v1", url=VERIFIED_CATL_URL):
    published = datetime(2026, 3, 10, tzinfo=timezone.utc)
    text = f"真实来源测试记录 {suffix}"
    news_id = hashlib.sha256(f"{url}|{text}".encode()).hexdigest()[:24]

    def result(task):
        return FinCUGEResult(
            task=task,
            answer="测试",
            confidence=0.8,
            decision="hint",
            decision_reason="test",
            request_id=f"{suffix}-{task}",
            raw_response={"task": task, "request_id": f"{suffix}-{task}"},
        )

    article = NewsArticle(
        news_id=news_id,
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title="迁移测试",
        text=text,
        source="宁德时代（CATL）官方网站",
        source_locator=url,
        published_at=published,
        published_at_precision="date",
        url=url,
    )
    analysis = NewsAnalysis(
        analysis_id=f"analysis-{suffix}",
        news_id=news_id,
        company_id=article.company_id,
        emotion=result("emotion"),
        news_category=result("newscat"),
        entity=result("entity"),
        source_locator="FinCUGE test",
    )
    return NewsRecord(article=article, analysis=analysis)


def test_news_article_compatibility_aliases_and_new_relationship_fields():
    article = make_record().article

    assert article.source_name == article.source
    assert article.publisher == article.source
    assert article.collected_at == article.retrieved_at
    assert str(article.original_url) == str(article.url)
    assert article.source_group_id is None
    assert article.duplicate_of is None
    assert article.event_id is None
    assert article.verification_notes is None


def test_sqlite_save_preserves_revision_and_all_model_requests(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    first = make_record("v1")
    second = make_record("v2")
    second.article = first.article
    second.analysis.news_id = first.article.news_id
    second.saved_at = first.saved_at + timedelta(seconds=1)

    store.save(first)
    store.save(second)

    assert len(store.list("cn_share:300750")) == 1
    assert store.counts()["materials"] == 1
    assert store.counts()["revisions"] == 2
    assert store.counts()["analysis_results"] == 6
    with sqlite3.connect(store.database_path) as connection:
        request_ids = {row[0] for row in connection.execute("SELECT request_id FROM analysis_results")}
    assert "v1-emotion" in request_ids
    assert "v2-emotion" in request_ids


def test_jsonl_migration_is_idempotent_and_rights_aware(tmp_path):
    source = tmp_path / "news.jsonl"
    original = make_record("legacy")
    source.write_text(original.model_dump_json() + "\n", encoding="utf-8")
    original_bytes = source.read_bytes()
    store = SQLiteNewsStore(tmp_path / "platform.db")

    first = migrate_jsonl(source, store)
    second = migrate_jsonl(source, store)

    assert first.status == "completed"
    assert first.migrated_records == 1
    assert first.database_records == 1
    assert second.status == "already_current"
    assert second.database_records == 1
    assert store.counts() == {
        "materials": 1,
        "revisions": 1,
        "analysis_results": 3,
        "migrations": 1,
    }
    assert source.read_bytes() == original_bytes
    backup = tmp_path / "backups" / f"news-v2-{first.source_hash[:12]}.jsonl"
    assert backup.read_bytes() == original_bytes

    migrated = store.get(original.article.news_id)
    assert migrated.article.text == original.article.text
    assert migrated.article.content_rights == ContentRights.unknown
    assert migrated.article.source_type == SourceType.company_official
    assert migrated.article.source_independence == SourceIndependence.self_disclosure
    assert migrated.article.verification_status == VerificationStatus.original_checked
    assert migrated.article.source_group_id == "source_group:catl_official"
    assert migrated.analysis.emotion.request_id == "legacy-emotion"

    service = NewsService(SimpleNamespace(), SimpleNamespace(), store)
    visible = service.list("300750")[0]
    assert visible.article.text != original.article.text
    assert "禁止展示" in visible.article.text
    assert visible.article.content_scope == ContentScope.metadata_only


def test_migration_conflict_rolls_back_without_migration_marker(tmp_path):
    store = SQLiteNewsStore(tmp_path / "platform.db")
    current = make_record("current")
    store.save(current)
    conflicting = make_record("conflicting")
    conflicting.article = current.article.model_copy(update={"title": "冲突标题"})

    with pytest.raises(AdapterError, match="冲突"):
        store.import_legacy([conflicting], "different-source-hash")

    assert store.counts()["materials"] == 1
    assert store.counts()["migrations"] == 0
    assert store.get(current.article.news_id).article.title == current.article.title


def test_unknown_rights_is_rejected_before_company_or_model_calls():
    class Forbidden:
        def __getattr__(self, name):
            raise AssertionError("权限校验前不应调用企业或模型")

    news_input = NewsInput(
        stock_code="300750",
        title="权限测试",
        text="不能进入模型的正文",
        source="测试",
        published_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        url="https://example.com/rights",
        content_rights=ContentRights.unknown,
    )
    service = NewsService(Forbidden(), Forbidden(), SimpleNamespace())

    with pytest.raises(AdapterError, match="禁止正文分析"):
        service.analyze(news_input)

import asyncio
import hashlib
import io
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePath
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings, strategies as st

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.config import Settings
from app.finsight.analysis import FinSightAnalysisService
from app.finsight.agent import AgentPlanner, FinSightAgent
from app.finsight.agent_store import AgentRepository
from app.finsight.agent_tools import AgentError, AgentTools, article_evidence
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.fetcher import FetchResult
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.maintenance import STEPS, run_maintenance
from app.finsight.models import (
    AgentAskRequest,
    AgentClaim,
    AnalysisResult,
    EvaluationReviewRequest,
    EventReviewRequest,
    RetrievalHit,
    RetrievalResponse,
    TopicAssignment,
)
from app.finsight.persistence import SQLiteConnection
from app.finsight.pgvector_retrieval import PgVectorRetrieval
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.postgres_business import TableSpec
from app.finsight.postgres_migration import PostgresBusinessMigration
from app.finsight.retrieval import BgeNewsRetrieval, RetrievalError
from app.finsight.router import create_finsight_router
from app.finsight.rss import parse_feed
from app.finsight.scheduler import FinSightScheduler, SchedulerBusyError
from app.finsight.scheduler_store import SchedulerRepository
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import PostgresTopicRepository, TopicRepository
from app.finsight.topics import extract_topics
from app.schemas import (
    ContentRights,
    ContentScope,
    EvidenceItem,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    SourceIndependence,
    SourceType,
    VerificationStatus,
)
from app.services.coverage import SourceCoverageService
from app.services.deduplication import content_fingerprint, deduplicate_news_by_title, title_identity
from app.services.evidence_registry import EvidenceRegistry
from app.services.relations import MaterialRelationService
from app.services.uploads import MAX_UPLOAD_BYTES, SecureUploadService
from app.services.validation import validate_evidence


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)
PROPERTY = settings(
    max_examples=20,
    deadline=None,
    database=None,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)


def _feed(name="item"):
    return f"""<rss version="2.0"><channel><item><title>人工智能产业动态</title>
    <link>https://www.stats.gov.cn/{name}</link><guid>{name}</guid>
    <pubDate>2026-11-27 09:30:00</pubDate><description>人工智能与制造业</description>
    </item></channel></rss>""".encode()


def _news(**changes):
    name = changes.pop("name", "item")
    records, errors, _ = parse_feed(_feed(name), SOURCES[0], NOW)
    assert not errors
    record = records[0].model_copy(update=changes)
    if "content" in changes and "content_hash" not in changes:
        record = record.model_copy(update={"content_hash": content_fingerprint(record.content)})
    return record


def _research_record(suffix, **changes):
    url = f"https://example.com/{suffix}"
    article = NewsArticle(
        news_id=hashlib.sha256(suffix.encode()).hexdigest()[:24],
        company_id="cn_share:300750", stock_code="300750", company_name="宁德时代",
        title=f"材料-{suffix}", text="共同材料正文", source="测试来源",
        source_type=SourceType.company_official, source_group_id=None,
        source_independence=SourceIndependence.unknown,
        verification_status=VerificationStatus.unverified,
        verification_notes="人工核对原始材料与发布渠道",
        source_locator=url, original_url=url, url=url,
        published_at=NOW, collected_at=NOW,
        content_scope=ContentScope.excerpt, content_rights=ContentRights.excerpt_only,
        document_type="annual_report", document_id=f"document:{suffix}",
        event_id=f"event:{suffix}",
    ).model_copy(update=changes)

    def result(task):
        return FinCUGEResult(
            task=task, answer="测试", decision="hint", decision_reason="测试模型输出",
            request_id=f"{suffix}:{task}", raw_response={"request_id": f"{suffix}:{task}"},
        )

    return NewsRecord(
        article=article,
        analysis=NewsAnalysis(
            analysis_id=f"analysis:{suffix}", news_id=article.news_id,
            company_id=article.company_id, emotion=result("emotion"),
            news_category=result("newscat"), entity=result("entity"), source_locator="test",
        ),
        saved_at=NOW,
    )


def _count(database_path, table):
    connection = sqlite3.connect(database_path)
    try:
        return connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


@contextmanager
def _without_windows_binary_flag():
    missing = object()
    value = os.__dict__.pop("O_BINARY", missing)
    try:
        yield
    finally:
        if value is not missing:
            os.O_BINARY = value


@PROPERTY
@given(count=st.integers(min_value=1, max_value=6))
def test_topic_registration_never_deletes_existing_assignments(count):
    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        records = [_news(name=str(index)) for index in range(count)]
        for record in records:
            store.upsert(record)
        repository = TopicRepository(store, TOPIC_DEFINITIONS)
        for record in records:
            for item in extract_topics(record):
                assert repository.save_assignment(item)
        before = _count(store.database_path, "news_topics")
        TopicRepository(store, TOPIC_DEFINITIONS)
        assert before > 0
        assert _count(store.database_path, "news_topics") == before


@PROPERTY
@given(identifier=st.text(alphabet="0123456789abcdef", min_size=24, max_size=24))
def test_dynamic_ids_keep_their_colons_through_routes_and_planning(identifier):
    news_id = f"news:{identifier}"
    event_id = f"event:{identifier}"
    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        store.upsert(_news(news_id=news_id))
        app = FastAPI()
        app.include_router(create_finsight_router(store, object()))
        with TestClient(app) as client:
            response = client.get(f"/api/finsight/news/{news_id}")
        assert response.status_code == 200
        assert response.json()["news_id"] == news_id
    plan = AgentPlanner(NOW).plan(f"查询事件 {event_id} 的时间线")
    assert plan["intent"] == "event_detail"
    assert plan["event_id"] == event_id


@PROPERTY
@given(triggers=st.lists(st.sampled_from(["manual", "scheduled"]), min_size=1, max_size=6))
def test_scheduler_reentry_never_duplicates_collection(triggers):
    class Fetcher:
        def __init__(self):
            self.calls = 0

        def fetch(self, source):
            self.calls += 1
            return FetchResult(content=_feed(), http_status=200)

    with TemporaryDirectory() as directory:
        database_path = Path(directory) / "finsight.db"
        store = SQLiteFinSightStore(database_path)
        fetcher = Fetcher()
        scheduler = FinSightScheduler(
            FinSightIngestionService(store, fetcher),
            SchedulerRepository(database_path),
            sources=[SOURCES[0]],
        )
        scheduler._run_lock.acquire()
        try:
            for trigger in triggers:
                if trigger == "scheduled":
                    assert scheduler.run_once(trigger=trigger) is None
                else:
                    with pytest.raises(SchedulerBusyError):
                        scheduler.run_once(trigger=trigger)
            assert fetcher.calls == 0
            assert scheduler.status().run_count == 0
        finally:
            scheduler._run_lock.release()
        assert scheduler.run_once().status == "available"
        assert scheduler.run_once().inserted_count == 0
        assert fetcher.calls == 2
        assert store.stats().news_total == 1
        assert scheduler.status().run_count == 2


@PROPERTY
@given(minutes=st.integers(min_value=-100, max_value=2000))
def test_scheduler_interval_validation_covers_the_whole_boundary(minutes):
    if 5 <= minutes <= 1440:
        scheduler = FinSightScheduler(object(), object(), sources=[], interval_minutes=minutes)
        assert scheduler.interval_minutes == minutes
    else:
        with pytest.raises(ValueError, match="5–1440"):
            FinSightScheduler(object(), object(), sources=[], interval_minutes=minutes)


@PROPERTY
@given(
    source_count=st.integers(min_value=1, max_value=1000),
    extra_count=st.integers(min_value=0, max_value=1000),
    run_id=st.uuids(),
    as_text=st.booleans(),
)
def test_diverged_runtime_state_aborts_before_any_migration_write(source_count, extra_count, run_id, as_text):
    class Connection:
        def __init__(self):
            self.calls = []

        def execute(self, sql, parameters=None):
            self.calls.append(sql)
            payload = {"run_id": run_id.hex + ":postgres"}
            return SimpleNamespace(fetchone=lambda: (
                source_count + extra_count,
                json.dumps(payload) if as_text else payload,
            ))

    connection = Connection()
    source = [{"run_count": source_count, "last_run_json": json.dumps({"run_id": run_id.hex})}]
    with pytest.raises(RuntimeError, match="较新或已分叉"):
        PostgresBusinessMigration._guard_scheduler_state(connection, source)
    assert connection.calls == ["SELECT run_count,last_run_json FROM scheduler_state WHERE singleton=1"]


@PROPERTY
@given(values=st.lists(st.text(max_size=30), max_size=8), fail=st.booleans())
def test_shared_sqlite_connection_is_atomic_on_failure(values, fail):
    class Database(SQLiteConnection):
        pass

    with TemporaryDirectory() as directory:
        database = Database()
        database.database_path = Path(directory) / "atomic.db"
        with database._connection() as connection:
            connection.execute("CREATE TABLE entries (value TEXT)")
        try:
            with database._connection() as connection:
                for value in values:
                    connection.execute("INSERT INTO entries VALUES (?)", (value,))
                if fail:
                    raise RuntimeError("injected rollback")
        except RuntimeError:
            assert fail
        assert _count(database.database_path, "entries") == (0 if fail else len(values))


@PROPERTY
@given(
    before=st.text(min_size=1, max_size=80),
    after=st.text(min_size=1, max_size=80),
    task=st.sampled_from(["emotion", "newscat", "entity"]),
)
def test_analysis_cannot_be_reused_for_a_different_content_hash(before, after, task):
    before_hash = content_fingerprint(before)
    after_hash = content_fingerprint(after)
    if before_hash == after_hash:
        return
    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        record = _news(content=before, content_hash=before_hash)
        store.upsert(record)
        store.save_analysis(AnalysisResult(
            analysis_id="analysis:old", news_id=record.news_id, task=task,
            status="completed", answer="fixture", request_id="request:old",
            raw_response={}, input_hash=before_hash, retrieved_at=NOW,
        ))
        assert store.completed_tasks(record.news_id, before_hash) == {task}
        changed = record.model_copy(update={"content": after, "content_hash": after_hash})
        store.upsert(changed)
        assert store.completed_tasks(record.news_id, after_hash) == set()
        assert store.current_analysis(task) == []
        assert record.news_id in {item.news_id for item in store.list_pending(None, 100)}


@PROPERTY
@given(
    publisher=st.text(alphabet="abc媒体财经_", min_size=1, max_size=20),
    source_id=st.text(alphabet="abc媒体财经_", min_size=1, max_size=20),
)
def test_exact_hash_duplicates_preserve_their_own_source_identity(publisher, source_id):
    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        first = _news(name="first")
        second = _news(
            name="second", publisher=publisher, source_name=publisher,
            source_id=source_id, collected_at=NOW + timedelta(seconds=1),
        )
        store.upsert(first)
        store.upsert(second)
        stored = store.get(second.news_id)
        assert stored.duplicate_of == first.news_id
        assert stored.publisher == publisher
        assert stored.source_name == publisher
        assert stored.source_id == source_id


@PROPERTY
@given(query=st.text(min_size=1, max_size=40))
def test_stale_vector_index_is_rejected_before_encoding_or_search(query):
    class Store:
        def status(self, expected):
            return {
                "current": False, "n_documents": 1, "manifest_hash": "a" * 64,
                "model_name": "fixture", "dimensions": 2,
            }

        def search_semantic(self, *args, **kwargs):
            pytest.fail("过期索引不得继续检索")

    class Encoder:
        allowed_root = None

        def _run(self, payload):
            pytest.fail("过期索引不得继续编码查询")

    with pytest.raises(RetrievalError) as error:
        PgVectorRetrieval(Store(), Encoder()).search([_news()], query)
    assert error.value.code == "index_stale"


@PROPERTY
@given(marker=st.sampled_from(["修订", "更正", "补充", "进展", "更新", "后续"]),
       score=st.floats(min_value=0.95, max_value=1.0))
def test_high_similarity_never_automatically_creates_a_fact_event(marker, score):
    with TemporaryDirectory() as directory:
        root = Path(directory)
        store = SQLiteFinSightStore(root / "finsight.db")
        left = _news(name="left")
        right = _news(name="right", title=f"人工智能产业动态{marker}", content=f"人工智能与制造业{marker}")
        for record in (left, right):
            store.upsert(record)
        records = [left, right]
        manifest = BgeNewsRetrieval.manifest(records)
        index = root / manifest
        index.mkdir()
        (root / "current.json").write_text(json.dumps({"version": manifest}), encoding="utf-8")
        (index / "documents.jsonl").write_text(
            "".join(json.dumps({"news_id": record.news_id}) + "\n" for record in records),
            encoding="utf-8",
        )
        np.savez(index / "vectors.npz", matrix=np.array([[1.0, score], [score, 1.0]]),
                 news_ids=np.array([record.news_id for record in records]))
        repository = EventRepository(store)
        run = FinSightEventService(repository, root).detect(records)
        assert run.new_candidate_count == 1
        assert repository.list_candidates()[0].status == "needs_review"
        assert _count(store.database_path, "finsight_events") == 0


@PROPERTY
@given(
    filename=st.sampled_from(["../../outside.txt", "../escape.md", "safe.markdown", "payload.pdf"]),
    kind=st.integers(min_value=0, max_value=3),
)
def test_upload_safety_and_cleanup_hold_across_platforms_and_inputs(filename, kind):
    payloads = {
        0: "正文".encode(),
        1: b"\xff\xfe",
        2: b"a" * (MAX_UPLOAD_BYTES + 1),
        3: b" ",
    }
    codes = {1: "invalid_encoding", 2: "file_too_large", 3: "empty_file"}
    with TemporaryDirectory() as directory:
        root = Path(directory) / "uploads"
        service = SecureUploadService(root)
        upload = UploadFile(file=io.BytesIO(payloads[kind]), filename=filename)
        with _without_windows_binary_flag():
            supported = Path(filename).suffix.lower() in {".txt", ".md", ".markdown"}
            if not supported:
                with pytest.raises(AdapterError) as error:
                    asyncio.run(service.read_text(upload))
                assert error.value.code == "invalid_file_type"
            elif kind == 0:
                assert asyncio.run(service.read_text(upload)) == "正文"
            else:
                with pytest.raises(AdapterError) as error:
                    asyncio.run(service.read_text(upload))
                assert error.value.code == codes[kind]
        assert not root.exists() or list(root.iterdir()) == []
        assert list(Path(directory).rglob("payload.bin")) == []


@PROPERTY
@given(platform=st.sampled_from(["nt", "posix"]), root=st.uuids())
def test_mineru_interpreter_path_is_portable(platform, root):
    root_path = PurePath("external") / root.hex
    with patch("app.config.os.name", platform):
        path = Settings(mineru_root=root_path).mineru_python
    expected = ("Scripts", "python.exe") if platform == "nt" else ("bin", "python")
    assert path.parts[-2:] == expected


@PROPERTY
@given(timeout=st.integers(min_value=-100, max_value=200))
def test_database_connection_timeout_is_bounded_and_forwarded(timeout):
    if not 1 <= timeout <= 60:
        with pytest.raises(ValueError, match="1–60"):
            PgVectorNewsStore("postgresql://unused", connect_timeout=timeout)
        return
    store = PgVectorNewsStore("postgresql://unused", connect_timeout=timeout)
    with patch("app.finsight.pgvector_store.psycopg.connect") as connect:
        store.connection_factory()
    connect.assert_called_once_with("postgresql://unused", connect_timeout=timeout)


@PROPERTY
@given(evidence_id=st.text(max_size=60))
def test_agent_never_accepts_an_unregistered_evidence_id(evidence_id):
    claim = AgentClaim(
        claim_id="claim:" + "1" * 24, claim_type="fact", text="unsupported fixture",
        evidence_ids=[evidence_id], support_status="supported", rule_id="database_count",
    )
    with pytest.raises(AgentError, match="未知 evidence_id"):
        FinSightAgent._validate([claim], [])


@PROPERTY
@given(quote=st.text(max_size=60))
def test_agent_source_statement_requires_a_quote_in_the_original_material(quote):
    evidence = article_evidence(_news())
    if quote in evidence.text:
        return
    claim = AgentClaim(
        claim_id="claim:" + "1" * 24, claim_type="source_statement", text="fixture statement",
        evidence_ids=[evidence.evidence_id], support_status="supported", quote=quote,
    )
    with pytest.raises(AgentError, match="来源陈述不在对应原文中"):
        FinSightAgent._validate([claim], [evidence])


@PROPERTY
@given(company=st.text(alphabet="甲乙丙丁测试科技能源汽车", min_size=1, max_size=6))
def test_semantic_neighbors_cannot_answer_for_an_absent_named_company(company):
    class Retrieval:
        def search(self, records, query, **kwargs):
            record = records[0]
            return RetrievalResponse(
                status="available", query=query,
                hits=[RetrievalHit(
                    news_id=record.news_id, title=record.title, original_url=record.original_url,
                    source_id=record.source_id, feed_id=record.feed_id,
                    published_at=record.published_at, score=1.0, semantic_score=0.99,
                    lexical_score=0, recall_sources="vector", excerpt=record.content,
                    content_scope=record.content_scope, model_name="fixture-retrieval",
                )],
                manifest_hash="a" * 64, model_name="fixture-retrieval",
                retrieval_method="hybrid_rrf", lexical_hit_count=0,
                vector_candidate_count=1, limitations=[],
            )

    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        store.upsert(_news(title="宏观统计数据", content="工业企业利润"))
        events = FinSightEventService(EventRepository(store), Path(directory))
        agent = FinSightAgent(
            AgentRepository(store), AgentTools(store, Retrieval(), events), lambda: NOW,
        )
        response = agent.run(AgentAskRequest(question=f"{company}公司近期经营怎么样？"))
        assert response.status == "missing"
        assert response.claims == []
        assert response.evidence == []
        assert response.unknowns


class AssignmentResult:
    def __init__(self, rows=(), rowcount=0):
        self.rows = rows
        self.rowcount = rowcount

    def fetchall(self):
        return self.rows


class AssignmentConnection:
    def __init__(self, existing):
        self.existing = set(existing)
        self.transactions = 0
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.closed = True

    @contextmanager
    def transaction(self):
        self.transactions += 1
        yield self

    def execute(self, sql, parameters=None):
        if "FROM jsonb_to_recordset" in sql:
            assert "AS item(" in sql
            assert "news_id text,topic_id text,input_hash text,match_version text" in sql
        payload = parameters[0].obj
        if sql.startswith("SELECT news_id,topic_id,input_hash,match_version FROM news_topics"):
            keys = {
                (item["news_id"], item["topic_id"], item["input_hash"], item["match_version"])
                for item in payload
            }
            return AssignmentResult(rows=list(keys & self.existing))
        assert sql.startswith("INSERT INTO news_topics")
        assert "created_at timestamptz" in sql
        inserted = 0
        for item in payload:
            key = (item["news_id"], item["topic_id"], item["input_hash"], item["match_version"])
            if key not in self.existing:
                self.existing.add(key)
                inserted += 1
        return AssignmentResult(rowcount=inserted)


@PROPERTY
@given(
    items=st.lists(st.tuples(
        st.text(alphabet="abc中文_:", min_size=1, max_size=8),
        st.text(alphabet="xyz主题_:", min_size=1, max_size=8),
    ), max_size=30),
    existing_indices=st.frozensets(st.integers(min_value=0, max_value=29)),
)
def test_batch_assignment_sql_is_typed_idempotent_and_counted_correctly(items, existing_indices):
    assignments = [TopicAssignment(
        news_id=news_id, topic_id=topic_id, input_hash="a" * 64,
        match_version="topic-alias-v1", matched_alias=topic_id, match_field="title",
        start_offset=0, end_offset=len(topic_id), evidence_text=topic_id,
    ) for news_id, topic_id in items]
    keys = [(item.news_id, item.topic_id, item.input_hash, item.match_version) for item in assignments]
    existing = {keys[index] for index in existing_indices if index < len(keys)}
    expected_new = len(set(keys) - existing)
    connection = AssignmentConnection(existing)
    repository = PostgresTopicRepository.__new__(PostgresTopicRepository)
    repository._session_state = threading.local()
    repository.postgres = SimpleNamespace(connection_factory=lambda: connection)
    assert repository.save_assignments(assignments) == (expected_new, len(items) - expected_new)
    if items:
        assert connection.transactions == 1
        assert connection.closed
    else:
        assert connection.transactions == 0
        assert not connection.closed


@PROPERTY
@given(
    prefix=st.sampled_from(["", "a", "9", " ", "，", "_"]),
    alias=st.sampled_from(["AI", "ai", "Ai"]),
    suffix=st.sampled_from(["", "a", "9", " ", "，", "_"]),
)
def test_cached_alias_patterns_preserve_boundaries_and_offsets(prefix, alias, suffix):
    title = f"{prefix}{alias}{suffix}"
    record = _news(title=title)
    matches = [
        item for item in extract_topics(record)
        if item.topic_id == "artificial_intelligence"
        and item.match_field == "title" and item.matched_alias.casefold() == "ai"
    ]
    if prefix in {"a", "9"} or suffix in {"a", "9"}:
        assert matches == []
    else:
        assert len(matches) == 1
        assert matches[0].matched_alias == alias
        assert (matches[0].start_offset, matches[0].end_offset) == (
            len(prefix), len(prefix) + len(alias),
        )


@PROPERTY
@given(failure=st.sampled_from(range(len(STEPS))))
def test_maintenance_stops_all_later_steps_after_any_failure(failure):
    calls = []
    payloads = {
        "analysis": {
            "runs": [], "analysis_stats": {
                "unanalyzed_news_count": 0, "partially_analyzed_news_count": 0,
                "news_total": 0, "fully_analyzed_news_count": 0,
                "task_success_count": 0, "task_error_attempt_count": 0,
            },
        },
        "index": {"status": {"status": "available", "current": True}},
        "vector": {"status": "available", "verification": {"top1_matches": True}},
        "topics": {"run": {"status": "available", "errors": []}},
        "events": {"run": {"status": "available", "errors": []}},
        "business": {
            "status": "available", "table_count": 0, "migrated_row_count": 0,
            "skipped_tables": [], "runtime_backend": "sqlite",
            "runtime_postgres_tables": [], "tables": {},
        },
    }

    def runner(step):
        calls.append(step.name)
        if step.name == STEPS[failure].name:
            raise RuntimeError("injected failure")
        return payloads[step.name]

    result = run_maintenance(runner)
    assert result["completed"] is False
    assert result["status"] == "error"
    assert calls == [step.name for step in STEPS[:failure + 1]]
    assert result["steps"][-1]["status"] == "error"


@PROPERTY
@given(moment=st.datetimes(
    min_value=datetime(1970, 1, 1), max_value=datetime(2100, 1, 1),
    timezones=st.timezones(),
))
def test_migration_preserves_timezone_meaning_for_aware_datetimes(moment):
    spec = TableSpec("example", ("at",), ("at",), timestamp_columns=frozenset({"at"}))
    value = PostgresBusinessMigration._value(spec, "at", moment.isoformat())
    assert datetime.fromisoformat(value) == moment.astimezone(timezone.utc)


@PROPERTY
@given(second_publisher=st.text(alphabet="甲乙丙媒体", min_size=1, max_size=10))
def test_duplicate_material_does_not_infer_source_independence(second_publisher):
    with TemporaryDirectory() as directory:
        store = SQLiteNewsStore(Path(directory) / "db")
        first = _research_record("first")
        second = _research_record(
            "second", source=second_publisher, source_name=second_publisher,
            publisher=second_publisher, collected_at=NOW + timedelta(seconds=1),
        )
        store.save(first)
        store.save(second)
        stored = store.get(second.article.news_id).article
        assert stored.duplicate_of == first.article.news_id
        assert stored.publisher == second_publisher
        assert stored.source_group_id is None
        assert stored.origin_publisher is None
        assert stored.source_independence == SourceIndependence.unknown


@PROPERTY
@given(source_type=st.sampled_from([
    SourceType.company_official, SourceType.exchange_disclosure, SourceType.financial_media,
]))
def test_classification_correction_preserves_evidence_and_model_history(source_type):
    with TemporaryDirectory() as directory:
        store = SQLiteNewsStore(Path(directory) / "db")
        original = _research_record(
            "official", source_type=SourceType.exchange_disclosure,
            source_group_id="source_group:original",
            source_independence=SourceIndependence.primary,
            verification_status=VerificationStatus.original_checked,
        )
        store.save(original)
        revisions_before = store.counts()["revisions"]
        content_hash = store.get(original.article.news_id).article.content_hash
        corrected = MaterialRelationService(store).correct_classification(
            original.article.news_id, source_type=source_type, document_type="annual_report",
            verification_notes="人工重新核对原始发布渠道和材料类型",
        )
        assert corrected.article.source_type == source_type
        assert corrected.article.document_type == "annual_report"
        assert corrected.article.document_id == original.article.document_id
        assert corrected.article.source_group_id == original.article.source_group_id
        assert corrected.article.event_id == original.article.event_id
        assert corrected.article.text == original.article.text
        assert corrected.article.content_hash == content_hash
        assert corrected.analysis.model_dump() == original.analysis.model_dump()
        assert store.counts()["revisions"] == revisions_before + 1


@PROPERTY
@given(count=st.integers(min_value=1, max_value=25))
def test_unknown_source_coverage_counts_events_not_materials(count):
    records = [SimpleNamespace(article=SimpleNamespace(
        news_id=f"news:{index}", source_type=SourceType.user_provided,
        source_group_id=None,
    )) for index in range(count)]
    event_keys = {f"news:{index}": f"event:{index // 2}" for index in range(count)}
    distinct_event_count = len(set(event_keys.values()))
    metrics = SourceCoverageService._concentration(records, [], {}, distinct_event_count)
    source_types = {
        item.source_type: item
        for item in SourceCoverageService._source_types(records, event_keys)
    }
    assert metrics.unknown_source_group_material_count == count
    assert metrics.unknown_independence_event_count == distinct_event_count
    assert metrics.status == "insufficient"
    assert metrics.hhi is None
    assert source_types[SourceType.user_provided].material_count == count
    assert source_types[SourceType.user_provided].event_count == distinct_event_count


@PROPERTY
@given(
    source=st.one_of(st.just("EFDW"), st.text(alphabet="EFDW模型财经 ", min_size=1, max_size=15)),
    value=st.floats(min_value=-1e9, max_value=1e9, allow_nan=False),
)
def test_only_efdw_can_supply_financial_evidence(source, value):
    item = EvidenceItem(
        evidence_id="efdw:test:metric", kind="financial_metric", source=source,
        source_locator="EFDW/test", title="营收", value=value,
    )
    valid, issues = validate_evidence([item])
    if source == "EFDW":
        assert valid == [item]
        assert issues == []
    else:
        assert valid == []
        assert len(issues) == 1
        assert "不是 EFDW" in issues[0].message


@PROPERTY
@given(
    identifiers=st.lists(st.text(alphabet="ab", min_size=1, max_size=3), min_size=1, max_size=8),
    include_existing=st.booleans(),
)
def test_duplicate_evidence_batch_never_leaves_partial_registration(identifiers, include_existing):
    def item(identifier):
        return EvidenceItem(
            evidence_id=identifier, kind="financial_metric", source="EFDW",
            source_locator="EFDW/test", title="营收", value=1,
        )

    if include_existing:
        identifiers.append("existing")
    registry = EvidenceRegistry([item("existing")])
    before = registry.list()
    duplicate = len(identifiers) != len(set(identifiers)) or "existing" in identifiers
    if duplicate:
        with pytest.raises(AdapterError):
            registry.register_all(item(identifier) for identifier in identifiers)
        assert registry.allowed_ids == {"existing"}
        assert registry.list() == before
    else:
        registry.register_all(item(identifier) for identifier in identifiers)
        assert registry.allowed_ids == frozenset({*identifiers, "existing"})


@PROPERTY
@given(reviewer=st.sampled_from([
    "model", "FinCUGE", "AGENT", " ai ", "AUTO", "automated", "模型", "自动",
]))
def test_automated_identity_cannot_be_used_as_a_human_reviewer(reviewer):
    with pytest.raises(ValueError, match="评审人必须是实际人工标识"):
        EventReviewRequest(
            candidate_id="candidate:" + "1" * 24, action="reject", reviewer=reviewer,
            verification_notes="人工核对原始材料和全部来源",
        )
    with pytest.raises(ValueError, match="评审人必须是实际人工标识"):
        EvaluationReviewRequest(
            news_id="news:" + "1" * 24, content_hash="a" * 64,
            reviewer=reviewer, human_labels={"entity": {"entity_type": "none"}},
        )


@PROPERTY
@given(confidence=st.one_of(
    st.just(float("nan")),
    st.floats(allow_nan=False, allow_infinity=False).filter(lambda value: not 0 <= value <= 1),
))
def test_invalid_model_confidence_is_an_error_not_a_completed_analysis(confidence):
    class Analyzer:
        def infer(self, task, text, event_type):
            return {
                "request_id": "invalid-confidence", "decision": "hint",
                "answer": "有效回答", "confidence": confidence,
            }

    with TemporaryDirectory() as directory:
        store = SQLiteFinSightStore(Path(directory) / "finsight.db")
        record = _news()
        store.upsert(record)
        run = FinSightAnalysisService(store, Analyzer()).run(news_id=record.news_id)
        assert run.status == "error"
        assert run.task_error_count == 1
        assert store.current_analysis("emotion") == []
        assert store.completed_tasks(record.news_id, record.content_hash) == set()
        assert _count(store.database_path, "news_analysis") == 1


@settings(max_examples=40)
@given(st.lists(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=1, max_size=80), max_size=30))
def test_title_deduplication_is_stable_idempotent_and_keeps_first_source(titles):
    records = [SimpleNamespace(title=title, index=index) for index, title in enumerate(titles)]
    result = deduplicate_news_by_title(records)
    keys = [title_identity(record.title) for record in result if title_identity(record.title)]
    assert len(keys) == len(set(keys))
    assert deduplicate_news_by_title(result) == result
    for record in result:
        key = title_identity(record.title)
        if key:
            assert next(candidate for candidate in records if title_identity(candidate.title) == key) is record


def test_title_deduplication_does_not_merge_different_decimal_numbers():
    records = [SimpleNamespace(title="债券利率1.90%"), SimpleNamespace(title="债券利率19%")]
    assert deduplicate_news_by_title(records) == records

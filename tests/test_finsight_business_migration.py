import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from app.finsight.agent_store import SCHEMA as AGENT_SCHEMA
from app.finsight.artifact_store import SCHEMA as ARTIFACT_SCHEMA
from app.finsight.briefing_store import SCHEMA as BRIEFING_SCHEMA
from app.finsight.company_store import SCHEMA as COMPANY_SCHEMA
from app.finsight.event_store import SCHEMA as EVENT_SCHEMA
from app.finsight.models import CollectionRun, SchedulerRunResult
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.postgres_business import TABLE_SPECS
from app.finsight.postgres_migration import PostgresBusinessMigration
from app.finsight.research_board_store import SCHEMA as RESEARCH_BOARD_SCHEMA
from app.finsight.research_run_store import SCHEMA as RESEARCH_RUN_SCHEMA
from app.finsight.rss import parse_feed
from app.finsight.scheduler_store import SCHEMA as SCHEDULER_SCHEMA, SchedulerRepository
from app.finsight.sources import SOURCES
from app.finsight.store import SCHEMA as CORE_SCHEMA, SQLiteFinSightStore
from app.finsight.topic_store import SCHEMA as TOPIC_SCHEMA


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)
SCHEMAS = (
    CORE_SCHEMA, EVENT_SCHEMA, TOPIC_SCHEMA, BRIEFING_SCHEMA, AGENT_SCHEMA,
    SCHEDULER_SCHEMA, COMPANY_SCHEMA, RESEARCH_BOARD_SCHEMA, RESEARCH_RUN_SCHEMA, ARTIFACT_SCHEMA,
)


def create_source(path):
    with sqlite3.connect(path) as connection:
        for schema in SCHEMAS:
            connection.executescript(schema)


def populate_source(path):
    create_source(path)
    store = SQLiteFinSightStore(path)
    payload = b"""<rss version="2.0"><channel><item><title><![CDATA[real ' % title]]></title>
    <link>https://www.stats.gov.cn/business</link><pubDate>2026-11-27 09:30:00</pubDate>
    <description><![CDATA[content '; DROP TABLE news;--]]></description></item></channel></rss>"""
    records, errors, _ = parse_feed(payload, SOURCES[0], NOW)
    assert not errors
    store.upsert(records[0])
    run = CollectionRun(
        run_id="collection:test",
        source_id=SOURCES[0].source_id,
        feed_id=SOURCES[0].feed_id,
        started_at=NOW,
        finished_at=NOW + timedelta(seconds=1),
        status="available",
        fetched_count=1,
        accepted_count=1,
        inserted_count=1,
    )
    store.start_run(run.model_copy(update={"finished_at": None, "status": "running"}))
    store.finish_run(run)
    scheduler = SchedulerRepository(path)
    batch = SchedulerRunResult(
        run_id="schedule:test", trigger="manual", started_at=NOW,
        finished_at=NOW + timedelta(seconds=2), status="available",
        feed_count=1, collection_count=1, inserted_count=1, duration_ms=2000,
    )
    scheduler.begin(batch.model_copy(update={"finished_at": None, "status": "running"}))
    scheduler.finish(batch)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO agent_sessions (session_id,question,created_at,status,record_json) VALUES (?,?,?,?,?)",
            ("session:test", "test question", NOW.isoformat(), "running", "{}"),
        )
        connection.execute(
            "INSERT INTO agent_tool_logs "
            "(session_id,sequence,tool,arguments_json,status,latency_ms,result_ids_json,error) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("session:test", 1, "search_news", json.dumps({"query": "真实"}),
             "available", 5, json.dumps([records[0].news_id]), None),
        )
    return records[0]


class Result:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class EchoConnection:
    def __init__(self):
        self.rows = {spec.name: {} for spec in TABLE_SPECS}
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    @contextmanager
    def transaction(self):
        yield self

    def execute(self, sql, parameters=None):
        self.calls.append((sql, parameters))
        if sql == "SELECT run_count,last_run_json FROM scheduler_state WHERE singleton=1":
            row = self.rows["scheduler_state"].get((1,))
            return Result([(row[1], row[2])] if row else [])
        if sql == "SELECT briefing_id,generated_at,record_json FROM briefings":
            return Result([
                (row[0], row[2], row[4])
                for row in self.rows["briefings"].values()
            ])
        if sql == "SELECT session_id,record_json FROM agent_sessions":
            return Result([(row[0], row[4]) for row in self.rows["agent_sessions"].values()])
        if sql == "SELECT id FROM agent_tool_logs":
            return Result([(row[0],) for row in self.rows["agent_tool_logs"].values()])
        if sql == "SELECT conversation_id FROM agent_conversations":
            return Result([(row[0],) for row in self.rows["agent_conversations"].values()])
        if sql == "SELECT topic_id,definition_json FROM topics":
            return Result([(row[0], row[3]) for row in self.rows["topics"].values()])
        if sql == "SELECT news_id,topic_id,input_hash,match_version FROM news_topics":
            return Result([row[:4] for row in self.rows["news_topics"].values()])
        if sql == "SELECT run_id,record_json FROM topic_runs":
            return Result([(row[0], row[4]) for row in self.rows["topic_runs"].values()])
        for spec in TABLE_SPECS:
            select = (
                f"SELECT {','.join(spec.columns)} FROM {spec.name} "
                f"ORDER BY {','.join(spec.primary_key)}"
            )
            if sql == select:
                rows = self.rows[spec.name]
                return Result(rows[key] for key in sorted(rows))
        match = re.match(r"INSERT INTO (\w+) \(([^)]+)\)", sql)
        if match:
            spec = next(item for item in TABLE_SPECS if item.name == match.group(1))
            columns = match.group(2).split(",")
            assert columns == list(spec.columns)
            assert len(parameters) == len(columns)
            key = tuple(parameters[columns.index(column)] for column in spec.primary_key)
            self.rows[spec.name][key] = parameters
        return Result()


def test_table_specs_cover_every_current_sqlite_column_and_primary_key(tmp_path):
    path = tmp_path / "finsight.db"
    create_source(path)
    with sqlite3.connect(path) as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }
        assert tables == {spec.name for spec in TABLE_SPECS}
        for spec in TABLE_SPECS:
            info = connection.execute(f"PRAGMA table_info({spec.name})").fetchall()
            assert tuple(row[1] for row in info) == spec.columns
            primary_key = tuple(row[1] for row in sorted(
                (row for row in info if row[5]), key=lambda row: row[5],
            ))
            assert primary_key == spec.primary_key


def test_unregistered_source_table_aborts_before_postgres_is_touched(tmp_path):
    path = tmp_path / "finsight.db"
    create_source(path)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE unregistered_business_data (id INTEGER)")
    postgres = PgVectorNewsStore(
        "postgresql://unused",
        connection_factory=lambda: (_ for _ in ()).throw(AssertionError("不应连接 PostgreSQL")),
    )
    with pytest.raises(RuntimeError, match="未登记业务表"):
        PostgresBusinessMigration(path, postgres).migrate()


def test_migration_is_repeatable_and_preserves_values_as_parameters(tmp_path):
    path = tmp_path / "finsight.db"
    record = populate_source(path)
    connection = EchoConnection()
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    first = migration.migrate()
    second = migration.migrate()
    assert first == second
    assert first["table_count"] == 24
    assert first["migrated_row_count"] == 5
    assert first["runtime_backend"] == "sqlite"
    assert first["tables"]["news"]["verification"] == "exact_ordered_rows"
    assert len(connection.rows["news"]) == 1
    news_writes = [call for call in connection.calls if call[0].startswith("INSERT INTO news ")]
    assert len(news_writes) == 2
    assert all(record.title not in sql and record.content not in sql for sql, _ in news_writes)
    assert all(record.title in parameters and record.content in parameters for _, parameters in news_writes)


def test_target_row_mismatch_is_an_error_not_a_success_report(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    original = connection.execute

    def lose_news_row(sql, parameters=None):
        result = original(sql, parameters)
        if sql.startswith("SELECT news_id,canonical_url") and sql.endswith("FROM news ORDER BY news_id"):
            return Result()
        return result

    connection.execute = lose_news_row
    with pytest.raises(RuntimeError, match="news 行数不一致"):
        migration.migrate()


def test_naive_timestamp_is_rejected(tmp_path):
    path = tmp_path / "finsight.db"
    create_source(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO collection_runs "
            "(run_id,source_id,feed_id,started_at,finished_at,status,record_json) "
            "VALUES (?,?,?,?,?,?,?)",
            ("run:naive", "source", "feed", "2026-11-27 02:00:00", None, "running", "{}"),
        )
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: EchoConnection()),
    )
    with pytest.raises(RuntimeError, match="缺少时区"):
        migration.migrate()


def test_postgres_runtime_scheduler_state_is_excluded_from_sqlite_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    sentinel = (1, 99, '{"status":"running"}')
    connection.rows["scheduler_state"][(1,)] = sentinel
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
        skip_tables={"scheduler_state"},
    )
    result = migration.migrate()
    assert result["table_count"] == 23
    assert result["migrated_row_count"] == 4
    assert result["skipped_tables"] == ["scheduler_state"]
    assert result["runtime_backend"] == "mixed"
    assert "scheduler_state" not in result["tables"]
    assert connection.rows["scheduler_state"][(1,)] == sentinel


def test_diverged_postgres_scheduler_state_cannot_be_overwritten_by_sqlite(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    sentinel = (1, 2, '{"run_id":"schedule:postgres-newer"}')
    connection.rows["scheduler_state"][(1,)] = sentinel
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="较新或已分叉"):
        migration.migrate()
    assert connection.rows["scheduler_state"][(1,)] == sentinel
    assert connection.rows["news"] == {}


def add_briefing(path, briefing_id="briefing:baseline", generated_at=NOW, record_json="{}"):
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO briefings (briefing_id,briefing_date,generated_at,status,record_json) "
            "VALUES (?,?,?,?,?)",
            (briefing_id, "2026-12-03", generated_at.isoformat(), "partial", record_json),
        )


def test_postgres_runtime_briefings_are_excluded_with_scheduler_state(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    add_briefing(path)
    connection = EchoConnection()
    sentinel = (
        "briefing:postgres-new", "2026-12-03", (NOW + timedelta(days=1)).isoformat(),
        "partial", '{"source":"postgres"}',
    )
    connection.rows["briefings"][("briefing:postgres-new",)] = sentinel
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
        skip_tables={"scheduler_state", "briefings"},
    )
    result = migration.migrate()
    assert result["table_count"] == 22
    assert result["migrated_row_count"] == 4
    assert result["skipped_tables"] == ["briefings", "scheduler_state"]
    assert connection.rows["briefings"][("briefing:postgres-new",)] == sentinel


def test_extra_postgres_briefing_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["briefings"][("briefing:postgres-new",)] = (
        "briefing:postgres-new", "2026-12-03", NOW.isoformat(), "partial", "{}",
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="简报状态较新或已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_newer_same_briefing_id_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    add_briefing(path, record_json='{"source":"sqlite"}')
    connection = EchoConnection()
    connection.rows["briefings"][("briefing:baseline",)] = (
        "briefing:baseline", "2026-12-03", (NOW + timedelta(hours=1)).isoformat(),
        "partial", '{"source":"postgres"}',
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="简报状态较新或已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_all_postgres_runtime_tables_are_excluded_together(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    session = (
        "session:postgres-new", "question", NOW.isoformat(), "available", '{"source":"postgres"}',
    )
    log = (99, "session:postgres-new", 1, "search_news", "{}", "available", 5, "[]", None)
    connection.rows["agent_sessions"][("session:postgres-new",)] = session
    connection.rows["agent_tool_logs"][(99,)] = log
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
        skip_tables={"scheduler_state", "briefings", "agent_sessions", "agent_tool_logs", "agent_conversations"},
    )
    result = migration.migrate()
    assert result["table_count"] == 19
    assert result["migrated_row_count"] == 2
    assert result["skipped_tables"] == [
        "agent_conversations", "agent_sessions", "agent_tool_logs", "briefings", "scheduler_state",
    ]
    assert connection.rows["agent_sessions"][("session:postgres-new",)] == session
    assert connection.rows["agent_tool_logs"][(99,)] == log


def test_extra_postgres_agent_session_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["agent_sessions"][("session:postgres-new",)] = (
        "session:postgres-new", "question", NOW.isoformat(), "available", "{}",
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="Agent 会话或工具日志已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_extra_postgres_agent_log_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["agent_sessions"][("session:test",)] = (
        "session:test", "test question", NOW.isoformat(), "running", "{}",
    )
    connection.rows["agent_tool_logs"][(99,)] = (
        99, "session:test", 1, "search_news", "{}", "available", 5, "[]", None,
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="Agent 会话或工具日志已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_topic_runtime_tables_are_excluded_with_other_backends(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    run = ("topic-run:new", NOW.isoformat(), NOW.isoformat(), "available", '{"source":"postgres"}')
    connection.rows["topic_runs"][("topic-run:new",)] = run
    migration = PostgresBusinessMigration(
        path,
        PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
        skip_tables={
            "scheduler_state", "briefings", "agent_sessions", "agent_tool_logs", "agent_conversations",
            "topics", "news_topics", "topic_runs",
        },
    )
    result = migration.migrate()
    assert result["table_count"] == 16
    assert result["migrated_row_count"] == 2
    assert result["skipped_tables"] == [
        "agent_conversations", "agent_sessions", "agent_tool_logs", "briefings",
        "news_topics", "scheduler_state", "topic_runs", "topics",
    ]
    assert connection.rows["topic_runs"][("topic-run:new",)] == run


def test_extra_postgres_topic_run_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["topic_runs"][("topic-run:new",)] = (
        "topic-run:new", NOW.isoformat(), NOW.isoformat(), "available", "{}",
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="主题定义、关联或构建批次已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_extra_postgres_topic_assignment_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["news_topics"][("news:new", "topic", "hash", "version")] = (
        "news:new", "topic", "hash", "version",
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )
    with pytest.raises(RuntimeError, match="主题定义、关联或构建批次已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}


def test_unknown_migration_skip_table_is_rejected(tmp_path):
    migration = PostgresBusinessMigration
    with pytest.raises(ValueError, match="未登记业务表"):
        migration(
            tmp_path / "finsight.db",
            PgVectorNewsStore("postgresql://unused"),
            skip_tables={"unknown"},
        )


def test_extra_postgres_conversation_blocks_unconfigured_migration(tmp_path):
    path = tmp_path / "finsight.db"
    populate_source(path)
    connection = EchoConnection()
    connection.rows["agent_conversations"][("conv:postgres-new",)] = (
        "conv:postgres-new", NOW.isoformat(), NOW.isoformat(), "{}",
    )
    migration = PostgresBusinessMigration(
        path, PgVectorNewsStore("postgresql://unused", connection_factory=lambda: connection),
    )

    with pytest.raises(RuntimeError, match="Agent 对话状态已分叉"):
        migration.migrate()
    assert connection.rows["news"] == {}

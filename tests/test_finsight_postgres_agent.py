import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest

from app.finsight.agent_store import AgentRepository, PostgresAgentRepository
from app.finsight.models import AgentConversationContext, AgentCoverage, AgentResponse, AgentToolTrace
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)


def trace():
    return AgentToolTrace(
        tool="search_news",
        arguments={"query": "人工智能", "top_k": 3},
        status="available",
        latency_ms=12,
        result_ids=["news:000000000000000000000001"],
        error=None,
    )


def response():
    return AgentResponse(
        session_id="session:test",
        question="测试问题",
        status="available",
        direct_answer="有来源的回答",
        claims=[],
        evidence=[],
        unknowns=[],
        tool_trace=[trace()],
        coverage=AgentCoverage(scope="test"),
        limitations=[],
        errors=[],
        created_at=NOW,
    )


class Result:
    def __init__(self, rows=(), rowcount=0):
        self.rows = list(rows)
        self.rowcount = rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self):
        self.sessions = {}
        self.conversations = {}
        self.logs = []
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
        if sql.startswith("INSERT INTO agent_sessions"):
            self.sessions[parameters[0]] = (*parameters[:4], parameters[4].obj, *parameters[5:])
            return Result(rowcount=1)
        if sql.startswith("INSERT INTO agent_conversations"):
            self.conversations.setdefault(
                parameters[0], (parameters[0], parameters[1], parameters[2], parameters[3].obj)
            )
            return Result(rowcount=1)
        if sql.startswith("UPDATE agent_conversations"):
            previous = self.conversations[parameters[2]]
            self.conversations[parameters[2]] = (
                previous[0], previous[1], parameters[0], parameters[1].obj
            )
            return Result(rowcount=1)
        if sql.startswith("INSERT INTO agent_tool_logs"):
            self.logs.append((
                len(self.logs) + 1, *parameters[:3], parameters[3].obj,
                parameters[4], parameters[5], parameters[6].obj, parameters[7],
            ))
            return Result(rowcount=1)
        if sql.startswith("UPDATE agent_sessions"):
            if parameters[2] not in self.sessions:
                return Result(rowcount=0)
            previous = self.sessions[parameters[2]]
            self.sessions[parameters[2]] = (
                previous[0], previous[1], previous[2], parameters[0], parameters[1].obj,
                *previous[5:],
            )
            return Result(rowcount=1)
        if sql.startswith("SELECT record_json FROM agent_sessions WHERE session_id="):
            row = self.sessions.get(parameters[0])
            return Result([(row[4],)] if row else [])
        if sql.startswith("SELECT COALESCE(MAX(turn_sequence),0)+1"):
            sequences = [
                row[8] or 0 for row in self.sessions.values()
                if len(row) > 8 and row[5] == parameters[0]
            ]
            return Result([(max(sequences, default=0) + 1,)])
        if sql.startswith("SELECT context_json FROM agent_conversations"):
            row = self.conversations.get(parameters[0])
            return Result([(row[3],)] if row else [])
        if sql.startswith("SELECT record_json FROM agent_sessions WHERE conversation_id="):
            rows = [
                row for row in self.sessions.values()
                if len(row) > 5 and row[5] == parameters[0] and row[3] != "running"
            ]
            rows.sort(key=lambda row: (row[8] or 0, row[2], row[0]), reverse=True)
            return Result([(row[4],) for row in rows[:parameters[1]]])
        if sql.startswith("SELECT record_json FROM agent_sessions WHERE status<>'running'"):
            rows = [row for row in self.sessions.values() if row[3] != "running"]
            rows.sort(key=lambda row: (row[2], row[0]), reverse=True)
            return Result([(row[4],) for row in rows[:parameters[0]]])
        if sql.startswith("SELECT tool,arguments_json,status,latency_ms,result_ids_json,error"):
            rows = [row for row in self.logs if row[1] == parameters[0]]
            rows.sort(key=lambda row: (row[2], row[0]))
            return Result([row[3:] for row in rows])
        return Result()


def test_postgres_agent_matches_sqlite_repository_contract(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    sqlite = AgentRepository(store)
    connection = Connection()
    postgres = PostgresAgentRepository(store, "postgresql://unused", lambda: connection)
    sqlite.start("session:test", "测试问题", NOW)
    postgres.start("session:test", "测试问题", NOW)
    assert sqlite.get("session:test") is None
    assert postgres.get("session:test") is None
    sqlite.log("session:test", 1, trace())
    postgres.log("session:test", 1, trace())
    result = response()
    assert sqlite.finish(result) == postgres.finish(result) == result
    assert sqlite.get("session:test") == postgres.get("session:test")
    assert sqlite.list() == postgres.list()
    assert sqlite.tool_logs("session:test") == postgres.tool_logs("session:test")
    assert sqlite.backend == "sqlite"
    assert postgres.backend == "postgres"


def test_postgres_finish_requires_existing_session(tmp_path):
    repository = PostgresAgentRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        "postgresql://unused",
        lambda: Connection(),
    )
    with pytest.raises(RuntimeError, match="尚未初始化"):
        repository.finish(response())


def test_postgres_agent_schema_and_json_text(tmp_path):
    connection = Connection()
    repository = PostgresAgentRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        "postgresql://unused",
        lambda: connection,
    )
    assert any("CREATE TABLE IF NOT EXISTS agent_sessions" in sql for sql, _ in connection.calls)
    assert any("CREATE TABLE IF NOT EXISTS agent_tool_logs" in sql for sql, _ in connection.calls)
    result = response()
    connection.sessions[result.session_id] = (
        result.session_id, result.question, NOW, result.status, result.model_dump_json(),
    )
    assert repository.get(result.session_id) == result
    assert repository.list() == [result]


def test_sqlite_legacy_agent_sessions_are_migrated_before_conversation_index(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    with sqlite3.connect(store.database_path) as connection:
        connection.execute("""
            CREATE TABLE agent_sessions (
                session_id TEXT PRIMARY KEY,
                question TEXT NOT NULL,
                created_at TEXT NOT NULL,
                status TEXT NOT NULL,
                record_json TEXT NOT NULL
            )
        """)

    repository = AgentRepository(store)
    repository.start(
        "session:new", "问题", NOW,
        conversation_id="conv:" + "a" * 32,
        resolved_question="改写后的问题",
        turn_sequence=1,
    )
    with sqlite3.connect(store.database_path) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(agent_sessions)")}
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(agent_sessions)")}

    assert {"conversation_id", "parent_session_id", "resolved_question", "turn_sequence"} <= columns
    assert "idx_agent_sessions_conversation" in indexes
    assert repository.context("conv:" + "a" * 32) is not None


def test_postgres_conversation_context_and_history_match_sqlite(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    sqlite = AgentRepository(store)
    connection = Connection()
    postgres = PostgresAgentRepository(store, "postgresql://unused", lambda: connection)
    conversation_id = "conv:" + "b" * 32
    context = AgentConversationContext(
        active_company_name="宁德时代",
        active_stock_code="300750",
        focused_evidence_ids=["news:" + "1" * 24 + ":article"],
        last_resolved_question="宁德时代近期经营怎么样？",
    )
    result = response().model_copy(update={
        "conversation_id": conversation_id,
        "resolved_question": "宁德时代近期经营怎么样？",
        "conversation_context": context,
    })

    for repository in (sqlite, postgres):
        repository.start(
            result.session_id, result.question, NOW,
            conversation_id=conversation_id,
            resolved_question=result.resolved_question,
            turn_sequence=1,
        )
        repository.finish(result)
        assert repository.context(conversation_id) == context
        assert repository.history(conversation_id) == [result]


def test_turn_sequence_does_not_stop_at_the_history_window(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    sqlite = AgentRepository(store)
    connection = Connection()
    postgres = PostgresAgentRepository(store, "postgresql://unused", lambda: connection)
    conversation_id = "conv:" + "c" * 32

    for repository in (sqlite, postgres):
        for index in range(1, 11):
            result = response().model_copy(update={
                "session_id": f"session:{index}",
                "conversation_id": conversation_id,
            })
            repository.start(
                result.session_id, result.question, NOW,
                conversation_id=conversation_id,
                turn_sequence=repository.next_sequence(conversation_id),
            )
            repository.finish(result)
        assert len(repository.history(conversation_id)) == 8
        assert repository.next_sequence(conversation_id) == 11

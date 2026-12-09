from __future__ import annotations

import json

from psycopg.types.json import Jsonb

from app.finsight.persistence import SQLiteConnection, decode_json, decode_model, postgres_write
from app.finsight.models import AgentConversationContext, AgentResponse, AgentToolTrace
from app.finsight.pgvector_store import PgVectorNewsStore


SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_sessions (
    session_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL,
    conversation_id TEXT,
    parent_session_id TEXT,
    resolved_question TEXT,
    turn_sequence INTEGER
);
CREATE TABLE IF NOT EXISTS agent_tool_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES agent_sessions(session_id) ON DELETE CASCADE,
    sequence INTEGER NOT NULL,
    tool TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    status TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    result_ids_json TEXT NOT NULL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS agent_conversations (
    conversation_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    context_json TEXT NOT NULL
);
"""


class AgentRepository(SQLiteConnection):
    backend = "sqlite"

    def __init__(self, news_store):
        self.news = news_store
        self.database_path = news_store.database_path
        with self._connection() as connection:
            connection.executescript(SCHEMA)
            columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(agent_sessions)")
            }
            for name in ("conversation_id", "parent_session_id", "resolved_question", "turn_sequence"):
                if name not in columns:
                    column_type = "INTEGER" if name == "turn_sequence" else "TEXT"
                    connection.execute(f"ALTER TABLE agent_sessions ADD COLUMN {name} {column_type}")
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_sessions_conversation "
                "ON agent_sessions(conversation_id,created_at,session_id)"
            )

    def start(
        self, session_id: str, question: str, created_at,
        conversation_id: str | None = None, parent_session_id: str | None = None,
        resolved_question: str | None = None, turn_sequence: int | None = None,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO agent_sessions "
                "(session_id,question,created_at,status,record_json,conversation_id,parent_session_id,resolved_question,turn_sequence) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    session_id, question, created_at.isoformat(), "running", "{}",
                    conversation_id, parent_session_id, resolved_question or question, turn_sequence,
                ),
            )
            if conversation_id:
                connection.execute(
                    "INSERT OR IGNORE INTO agent_conversations "
                    "(conversation_id,created_at,updated_at,context_json) VALUES (?,?,?,?)",
                    (conversation_id, created_at.isoformat(), created_at.isoformat(), "{}"),
                )

    def log(self, session_id: str, sequence: int, trace: AgentToolTrace) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO agent_tool_logs "
                "(session_id,sequence,tool,arguments_json,status,latency_ms,result_ids_json,error) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    session_id, sequence, trace.tool,
                    json.dumps(trace.arguments, ensure_ascii=False), trace.status,
                    trace.latency_ms, json.dumps(trace.result_ids), trace.error,
                ),
            )

    def finish(self, response: AgentResponse) -> AgentResponse:
        with self._connection() as connection:
            connection.execute(
                "UPDATE agent_sessions SET status=?,record_json=? WHERE session_id=?",
                (response.status, response.model_dump_json(), response.session_id),
            )
            if response.conversation_id and response.conversation_context:
                connection.execute(
                    "UPDATE agent_conversations SET updated_at=?,context_json=? WHERE conversation_id=?",
                    (
                        response.created_at.isoformat(),
                        response.conversation_context.model_dump_json(),
                        response.conversation_id,
                    ),
                )
        return response

    def next_sequence(self, conversation_id: str) -> int:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(turn_sequence),0)+1 FROM agent_sessions WHERE conversation_id=?",
                (conversation_id,),
            ).fetchone()
        return int(row[0])

    def context(self, conversation_id: str) -> AgentConversationContext | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT context_json FROM agent_conversations WHERE conversation_id=?", (conversation_id,)
            ).fetchone()
        if row is None:
            return None
        return AgentConversationContext() if row["context_json"] == "{}" else AgentConversationContext.model_validate_json(
            row["context_json"]
        )

    def history(self, conversation_id: str, limit=8) -> list[AgentResponse]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM agent_sessions "
                "WHERE conversation_id=? AND status<>'running' "
                "ORDER BY turn_sequence DESC,created_at DESC,session_id DESC LIMIT ?",
                (conversation_id, limit),
            ).fetchall()
        return [
            AgentResponse.model_validate_json(row["record_json"])
            for row in reversed(rows) if row["record_json"] != "{}"
        ]

    def get(self, session_id: str) -> AgentResponse | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT record_json FROM agent_sessions WHERE session_id=?", (session_id,)
            ).fetchone()
        return AgentResponse.model_validate_json(row["record_json"]) if row and row["record_json"] != "{}" else None

    def list(self, limit=20) -> list[AgentResponse]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM agent_sessions WHERE status<>'running' "
                "ORDER BY created_at DESC,session_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [AgentResponse.model_validate_json(row["record_json"]) for row in rows]

    def tool_logs(self, session_id: str) -> list[AgentToolTrace]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM agent_tool_logs WHERE session_id=? ORDER BY sequence,id",
                (session_id,),
            ).fetchall()
        return [AgentToolTrace(
            tool=row["tool"],
            arguments=json.loads(row["arguments_json"]),
            status=row["status"],
            latency_ms=row["latency_ms"],
            result_ids=json.loads(row["result_ids_json"]),
            error=row["error"],
        ) for row in rows]


class PostgresAgentRepository:
    backend = "postgres"

    def __init__(self, news_store, dsn: str, connection_factory=None):
        self.news = news_store
        self.postgres = PgVectorNewsStore(dsn, connection_factory)
        self.postgres.initialize()

    def start(
        self, session_id: str, question: str, created_at,
        conversation_id: str | None = None, parent_session_id: str | None = None,
        resolved_question: str | None = None, turn_sequence: int | None = None,
    ) -> None:
        with postgres_write(self.postgres) as connection:
            connection.execute(
                "INSERT INTO agent_sessions "
                "(session_id,question,created_at,status,record_json,conversation_id,parent_session_id,resolved_question,turn_sequence) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    session_id, question, created_at, "running", Jsonb({}),
                    conversation_id, parent_session_id, resolved_question or question, turn_sequence,
                ),
            )
            if conversation_id:
                connection.execute(
                    "INSERT INTO agent_conversations (conversation_id,created_at,updated_at,context_json) "
                    "VALUES (%s,%s,%s,%s) ON CONFLICT (conversation_id) DO NOTHING",
                    (conversation_id, created_at, created_at, Jsonb({})),
                )

    def log(self, session_id: str, sequence: int, trace: AgentToolTrace) -> None:
        with postgres_write(self.postgres) as connection:
            connection.execute(
                "INSERT INTO agent_tool_logs "
                "(session_id,sequence,tool,arguments_json,status,latency_ms,result_ids_json,error) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    session_id, sequence, trace.tool, Jsonb(trace.arguments), trace.status,
                    trace.latency_ms, Jsonb(trace.result_ids), trace.error,
                ),
            )

    def finish(self, response: AgentResponse) -> AgentResponse:
        with postgres_write(self.postgres) as connection:
            cursor = connection.execute(
                "UPDATE agent_sessions SET status=%s,record_json=%s WHERE session_id=%s",
                (response.status, Jsonb(response.model_dump(mode="json")), response.session_id),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("Agent 会话尚未初始化，不能完成")
            if response.conversation_id and response.conversation_context:
                connection.execute(
                    "UPDATE agent_conversations SET updated_at=%s,context_json=%s WHERE conversation_id=%s",
                    (
                        response.created_at,
                        Jsonb(response.conversation_context.model_dump(mode="json")),
                        response.conversation_id,
                    ),
                )
        return response

    def next_sequence(self, conversation_id: str) -> int:
        with self.postgres.connection_factory() as connection:
            row = connection.execute(
                "SELECT COALESCE(MAX(turn_sequence),0)+1 FROM agent_sessions WHERE conversation_id=%s",
                (conversation_id,),
            ).fetchone()
        return int(row[0])

    def context(self, conversation_id: str) -> AgentConversationContext | None:
        with self.postgres.connection_factory() as connection:
            row = connection.execute(
                "SELECT context_json FROM agent_conversations WHERE conversation_id=%s", (conversation_id,)
            ).fetchone()
        if row is None:
            return None
        value = decode_json(row[0])
        return AgentConversationContext() if value == {} else AgentConversationContext.model_validate(value)

    def history(self, conversation_id: str, limit=8) -> list[AgentResponse]:
        with self.postgres.connection_factory() as connection:
            rows = connection.execute(
                "SELECT record_json FROM agent_sessions "
                "WHERE conversation_id=%s AND status<>'running' "
                "ORDER BY turn_sequence DESC,created_at DESC,session_id DESC LIMIT %s",
                (conversation_id, limit),
            ).fetchall()
        return [
            decode_model(AgentResponse, row[0])
            for row in reversed(rows) if row[0] not in ("{}", {})
        ]

    def get(self, session_id: str) -> AgentResponse | None:
        with self.postgres.connection_factory() as connection:
            row = connection.execute(
                "SELECT record_json FROM agent_sessions WHERE session_id=%s", (session_id,)
            ).fetchone()
        if row is None or row[0] == "{}" or row[0] == {}:
            return None
        return decode_model(AgentResponse, row[0])

    def list(self, limit=20) -> list[AgentResponse]:
        with self.postgres.connection_factory() as connection:
            rows = connection.execute(
                "SELECT record_json FROM agent_sessions WHERE status<>'running' "
                "ORDER BY created_at DESC,session_id LIMIT %s",
                (limit,),
            ).fetchall()
        return [decode_model(AgentResponse, row[0]) for row in rows]

    def tool_logs(self, session_id: str) -> list[AgentToolTrace]:
        with self.postgres.connection_factory() as connection:
            rows = connection.execute(
                "SELECT tool,arguments_json,status,latency_ms,result_ids_json,error "
                "FROM agent_tool_logs WHERE session_id=%s ORDER BY sequence,id",
                (session_id,),
            ).fetchall()
        return [AgentToolTrace(
            tool=row[0],
            arguments=decode_json(row[1]),
            status=row[2],
            latency_ms=row[3],
            result_ids=decode_json(row[4]),
            error=row[5],
        ) for row in rows]

from __future__ import annotations

import threading
from contextlib import contextmanager
from datetime import datetime

from app.finsight.persistence import SQLiteConnection, decode_model
from app.finsight.models import (
    TopicAssignment,
    TopicBuildRun,
    TopicDefinition,
    TopicNewsItem,
    TopicSummary,
    NewsItem,
)
from psycopg.types.json import Jsonb

from app.finsight.topic_definitions import TOPIC_VERSION
from app.finsight.pgvector_store import PgVectorNewsStore
from app.schemas import utc_now


SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
    topic_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL,
    match_version TEXT NOT NULL,
    definition_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS news_topics (
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    topic_id TEXT NOT NULL REFERENCES topics(topic_id) ON DELETE CASCADE,
    input_hash TEXT NOT NULL,
    match_version TEXT NOT NULL,
    matched_alias TEXT NOT NULL,
    match_field TEXT NOT NULL,
    start_offset INTEGER NOT NULL,
    end_offset INTEGER NOT NULL,
    evidence_text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(news_id,topic_id,input_hash,match_version)
);
CREATE INDEX IF NOT EXISTS idx_finsight_news_topics_current ON news_topics(topic_id,match_version,input_hash);
CREATE TABLE IF NOT EXISTS topic_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL
);
"""


class TopicRepository(SQLiteConnection):
    backend = "sqlite"

    def __init__(self, news_store, definitions):
        self.news = news_store
        self.database_path = news_store.database_path
        self._lock = news_store._lock
        with self._connection() as connection:
            connection.executescript(SCHEMA)
            for definition in definitions:
                connection.execute(
                    "INSERT INTO topics (topic_id,canonical_name,match_version,definition_json) "
                    "VALUES (?,?,?,?) ON CONFLICT(topic_id) DO UPDATE SET "
                    "canonical_name=excluded.canonical_name,match_version=excluded.match_version,"
                    "definition_json=excluded.definition_json",
                    (
                        definition.topic_id,
                        definition.canonical_name,
                        definition.match_version,
                        definition.model_dump_json(),
                    ),
                )

    def save_assignments(self, assignments) -> tuple[int, int]:
        assignments = list(assignments)
        if not assignments:
            return 0, 0
        with self._lock, self._connection() as connection:
            cursor = connection.executemany(
                "INSERT OR IGNORE INTO news_topics "
                "(news_id,topic_id,input_hash,match_version,matched_alias,match_field,start_offset,end_offset,evidence_text,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                [(
                    assignment.news_id, assignment.topic_id, assignment.input_hash,
                    assignment.match_version, assignment.matched_alias, assignment.match_field,
                    assignment.start_offset, assignment.end_offset, assignment.evidence_text,
                    utc_now().isoformat(),
                ) for assignment in assignments],
            )
            inserted = cursor.rowcount
        return inserted, len(assignments) - inserted

    def save_assignment(self, assignment: TopicAssignment) -> bool:
        with self._lock, self._connection() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO news_topics "
                "(news_id,topic_id,input_hash,match_version,matched_alias,match_field,start_offset,end_offset,evidence_text,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    assignment.news_id, assignment.topic_id, assignment.input_hash,
                    assignment.match_version, assignment.matched_alias, assignment.match_field,
                    assignment.start_offset, assignment.end_offset, assignment.evidence_text,
                    utc_now().isoformat(),
                ),
            )
            return cursor.rowcount == 1

    def summary(self, topic: TopicDefinition, event_count=0) -> TopicSummary:
        with self._connection() as connection:
            count = connection.execute(
                "SELECT COUNT(DISTINCT nt.news_id) FROM news_topics nt JOIN news n ON n.news_id=nt.news_id "
                "AND n.content_hash=nt.input_hash WHERE nt.topic_id=? AND nt.match_version=?",
                (topic.topic_id, topic.match_version),
            ).fetchone()[0]
        return TopicSummary(
            topic_id=topic.topic_id,
            canonical_name=topic.canonical_name,
            aliases=topic.aliases,
            topic_type=topic.topic_type,
            match_version=topic.match_version,
            news_count=count,
            event_count=event_count,
        )

    def news_for_topic(self, topic_id: str, limit=50) -> list[TopicNewsItem]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT n.record_json,nt.matched_alias,nt.match_field,nt.start_offset,nt.end_offset,nt.evidence_text "
                "FROM news_topics nt JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=? AND nt.match_version=? "
                "ORDER BY n.published_at IS NULL,n.published_at DESC,nt.news_id LIMIT ?",
                (topic_id, TOPIC_VERSION, limit),
            ).fetchall()
        items = []
        for row in rows:
            record = NewsItem.model_validate_json(row["record_json"])
            items.append(TopicNewsItem(
                news_id=record.news_id,
                title=record.title,
                original_url=record.original_url,
                published_at=record.published_at,
                matched_alias=row["matched_alias"],
                match_field=row["match_field"],
                start_offset=row["start_offset"],
                end_offset=row["end_offset"],
                evidence_text=row["evidence_text"],
            ))
        return items

    def event_ids_for_topic(self, topic_id: str) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT m.event_id FROM finsight_event_members m "
                "JOIN news_topics nt ON nt.news_id=m.news_id "
                "JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=? AND nt.match_version=?",
                (topic_id, TOPIC_VERSION),
            ).fetchall()
        return [row["event_id"] for row in rows]

    def publication_rows(self, topic_id: str) -> list[tuple[str, str | None]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT nt.news_id,n.published_at FROM news_topics nt "
                "JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=? AND nt.match_version=?",
                (topic_id, TOPIC_VERSION),
            ).fetchall()
        return [(row["news_id"], row["published_at"]) for row in rows]

    def start_run(self, run: TopicBuildRun) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO topic_runs (run_id,started_at,finished_at,status,record_json) VALUES (?,?,?,?,?)",
                (run.run_id, run.started_at.isoformat(), None, run.status, run.model_dump_json()),
            )

    def finish_run(self, run: TopicBuildRun) -> TopicBuildRun:
        with self._connection() as connection:
            connection.execute(
                "UPDATE topic_runs SET finished_at=?,status=?,record_json=? WHERE run_id=?",
                (run.finished_at.isoformat() if run.finished_at else None,
                 run.status, run.model_dump_json(), run.run_id),
            )
        return run

    def list_runs(self, limit=20) -> list[TopicBuildRun]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM topic_runs ORDER BY started_at DESC,run_id LIMIT ?", (limit,)
            ).fetchall()
        return [TopicBuildRun.model_validate_json(row["record_json"]) for row in rows]


class PostgresTopicRepository:
    backend = "postgres"

    def __init__(self, news_store, definitions, dsn: str, connection_factory=None):
        self.news = news_store
        self._session_state = threading.local()
        self.postgres = PgVectorNewsStore(dsn, connection_factory)
        self.postgres.initialize()
        with self._connection() as connection:
            with connection.transaction():
                for definition in definitions:
                    connection.execute(
                        "INSERT INTO topics (topic_id,canonical_name,match_version,definition_json) "
                        "VALUES (%s,%s,%s,%s) ON CONFLICT(topic_id) DO UPDATE SET "
                        "canonical_name=excluded.canonical_name,match_version=excluded.match_version,"
                        "definition_json=excluded.definition_json",
                        (
                            definition.topic_id, definition.canonical_name,
                            definition.match_version, Jsonb(definition.model_dump(mode="json")),
                        ),
                    )

    @contextmanager
    def session(self):
        with self.postgres.connection_factory() as connection:
            previous = getattr(self._session_state, "connection", None)
            self._session_state.connection = connection
            try:
                yield
            finally:
                if previous is None:
                    del self._session_state.connection
                else:
                    self._session_state.connection = previous

    @contextmanager
    def _connection(self):
        connection = getattr(self._session_state, "connection", None)
        if connection is not None:
            yield connection
            return
        with self.postgres.connection_factory() as connection:
            yield connection

    def existing_assignment_keys(self, connection, assignments) -> set[tuple[str, str, str, str]]:
        rows = connection.execute(
            "SELECT news_id,topic_id,input_hash,match_version FROM news_topics "
            "WHERE (news_id,topic_id,input_hash,match_version) IN "
            "(SELECT news_id,topic_id,input_hash,match_version FROM jsonb_to_recordset(%s) AS item("
            "news_id text,topic_id text,input_hash text,match_version text))",
            (Jsonb([
                {
                    "news_id": assignment.news_id,
                    "topic_id": assignment.topic_id,
                    "input_hash": assignment.input_hash,
                    "match_version": assignment.match_version,
                }
                for assignment in assignments
            ]),),
        ).fetchall()
        return {tuple(row) for row in rows}

    def save_assignments(self, assignments) -> tuple[int, int]:
        assignments = list(assignments)
        if not assignments:
            return 0, 0
        requested_count = len(assignments)
        with self._connection() as connection:
            with connection.transaction():
                existing_keys = self.existing_assignment_keys(connection, assignments)
                assignments = [
                    assignment for assignment in assignments
                    if (
                        assignment.news_id, assignment.topic_id, assignment.input_hash, assignment.match_version
                    ) not in existing_keys
                ]
                if not assignments:
                    return 0, requested_count
                cursor = connection.execute(
                    "INSERT INTO news_topics "
                    "(news_id,topic_id,input_hash,match_version,matched_alias,match_field,start_offset,end_offset,evidence_text,created_at) "
                    "SELECT news_id,topic_id,input_hash,match_version,matched_alias,match_field,start_offset,end_offset,evidence_text,created_at "
                    "FROM jsonb_to_recordset(%s) AS item("
                    "news_id text,topic_id text,input_hash text,match_version text,matched_alias text,"
                    "match_field text,start_offset integer,end_offset integer,evidence_text text,created_at timestamptz) "
                    "ON CONFLICT(news_id,topic_id,input_hash,match_version) DO NOTHING",
                    (Jsonb([
                        {
                            "news_id": assignment.news_id,
                            "topic_id": assignment.topic_id,
                            "input_hash": assignment.input_hash,
                            "match_version": assignment.match_version,
                            "matched_alias": assignment.matched_alias,
                            "match_field": assignment.match_field,
                            "start_offset": assignment.start_offset,
                            "end_offset": assignment.end_offset,
                            "evidence_text": assignment.evidence_text,
                            "created_at": utc_now().isoformat(),
                        }
                        for assignment in assignments
                    ]),),
                )
                inserted = cursor.rowcount
        return inserted, requested_count - inserted

    def save_assignment(self, assignment: TopicAssignment) -> bool:
        with self._connection() as connection:
            with connection.transaction():
                cursor = connection.execute(
                    "INSERT INTO news_topics "
                    "(news_id,topic_id,input_hash,match_version,matched_alias,match_field,start_offset,end_offset,evidence_text,created_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT(news_id,topic_id,input_hash,match_version) DO NOTHING",
                    (
                        assignment.news_id, assignment.topic_id, assignment.input_hash,
                        assignment.match_version, assignment.matched_alias, assignment.match_field,
                        assignment.start_offset, assignment.end_offset, assignment.evidence_text, utc_now(),
                    ),
                )
                return cursor.rowcount == 1

    def summary(self, topic: TopicDefinition, event_count=0) -> TopicSummary:
        with self._connection() as connection:
            count = connection.execute(
                "SELECT COUNT(DISTINCT nt.news_id) FROM news_topics nt JOIN news n ON n.news_id=nt.news_id "
                "AND n.content_hash=nt.input_hash WHERE nt.topic_id=%s AND nt.match_version=%s",
                (topic.topic_id, topic.match_version),
            ).fetchone()[0]
        return TopicSummary(
            topic_id=topic.topic_id,
            canonical_name=topic.canonical_name,
            aliases=topic.aliases,
            topic_type=topic.topic_type,
            match_version=topic.match_version,
            news_count=count,
            event_count=event_count,
        )

    def news_for_topic(self, topic_id: str, limit=50) -> list[TopicNewsItem]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT n.record_json,nt.matched_alias,nt.match_field,nt.start_offset,nt.end_offset,nt.evidence_text "
                "FROM news_topics nt JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=%s AND nt.match_version=%s "
                "ORDER BY n.published_at IS NULL,n.published_at DESC,nt.news_id LIMIT %s",
                (topic_id, TOPIC_VERSION, limit),
            ).fetchall()
        items = []
        for row in rows:
            record = decode_model(NewsItem, row[0])
            items.append(TopicNewsItem(
                news_id=record.news_id,
                title=record.title,
                original_url=record.original_url,
                published_at=record.published_at,
                matched_alias=row[1],
                match_field=row[2],
                start_offset=row[3],
                end_offset=row[4],
                evidence_text=row[5],
            ))
        return items

    def event_ids_for_topic(self, topic_id: str) -> list[str]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT m.event_id FROM finsight_event_members m "
                "JOIN news_topics nt ON nt.news_id=m.news_id "
                "JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=%s AND nt.match_version=%s",
                (topic_id, TOPIC_VERSION),
            ).fetchall()
        return [row[0] for row in rows]

    def publication_rows(self, topic_id: str) -> list[tuple[str, str | None]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT nt.news_id,n.published_at FROM news_topics nt "
                "JOIN news n ON n.news_id=nt.news_id AND n.content_hash=nt.input_hash "
                "WHERE nt.topic_id=%s AND nt.match_version=%s",
                (topic_id, TOPIC_VERSION),
            ).fetchall()
        return [(row[0], row[1].isoformat() if isinstance(row[1], datetime) else row[1]) for row in rows]

    def start_run(self, run: TopicBuildRun) -> None:
        with self._connection() as connection:
            with connection.transaction():
                connection.execute(
                    "INSERT INTO topic_runs (run_id,started_at,finished_at,status,record_json) VALUES (%s,%s,%s,%s,%s)",
                    (run.run_id, run.started_at, None, run.status, Jsonb(run.model_dump(mode="json"))),
                )

    def finish_run(self, run: TopicBuildRun) -> TopicBuildRun:
        with self._connection() as connection:
            with connection.transaction():
                connection.execute(
                    "UPDATE topic_runs SET finished_at=%s,status=%s,record_json=%s WHERE run_id=%s",
                    (run.finished_at, run.status, Jsonb(run.model_dump(mode="json")), run.run_id),
                )
        return run

    def list_runs(self, limit=20) -> list[TopicBuildRun]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM topic_runs ORDER BY started_at DESC,run_id LIMIT %s",
                (limit,),
            ).fetchall()
        return [decode_model(TopicBuildRun, row[0]) for row in rows]

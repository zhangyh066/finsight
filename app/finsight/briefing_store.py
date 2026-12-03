from __future__ import annotations

import sqlite3
from contextlib import contextmanager

from psycopg.types.json import Jsonb

from app.finsight.models import Briefing
from app.finsight.pgvector_store import PgVectorNewsStore


SCHEMA = """
CREATE TABLE IF NOT EXISTS briefings (
    briefing_id TEXT PRIMARY KEY,
    briefing_date TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_briefings_date ON briefings(briefing_date,generated_at);
"""


class BriefingRepository:
    backend = "sqlite"

    def __init__(self, news_store):
        self.news = news_store
        with self._connection() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.news.database_path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA journal_mode=WAL")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def save(self, briefing: Briefing) -> Briefing:
        with self.news._lock, self._connection() as connection:
            connection.execute(
                "INSERT INTO briefings (briefing_id,briefing_date,generated_at,status,record_json) "
                "VALUES (?,?,?,?,?) ON CONFLICT(briefing_id) DO UPDATE SET "
                "generated_at=excluded.generated_at,status=excluded.status,record_json=excluded.record_json",
                (
                    briefing.briefing_id, briefing.briefing_date, briefing.generated_at.isoformat(),
                    briefing.status, briefing.model_dump_json(),
                ),
            )
        return briefing

    def get(self, briefing_id: str) -> Briefing | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT record_json FROM briefings WHERE briefing_id=?", (briefing_id,)
            ).fetchone()
        return Briefing.model_validate_json(row["record_json"]) if row else None

    def list(self, limit=20) -> list[Briefing]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM briefings ORDER BY generated_at DESC,briefing_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [Briefing.model_validate_json(row["record_json"]) for row in rows]


class PostgresBriefingRepository:
    backend = "postgres"

    def __init__(self, news_store, dsn: str, connection_factory=None):
        self.news = news_store
        self.postgres = PgVectorNewsStore(dsn, connection_factory)
        self.postgres.initialize()

    @staticmethod
    def _parse(payload) -> Briefing:
        return Briefing.model_validate_json(payload) if isinstance(payload, str) else Briefing.model_validate(payload)

    def save(self, briefing: Briefing) -> Briefing:
        with self.postgres.connection_factory() as connection:
            with connection.transaction():
                connection.execute(
                    "INSERT INTO briefings (briefing_id,briefing_date,generated_at,status,record_json) "
                    "VALUES (%s,%s,%s,%s,%s) ON CONFLICT(briefing_id) DO UPDATE SET "
                    "generated_at=excluded.generated_at,status=excluded.status,record_json=excluded.record_json",
                    (
                        briefing.briefing_id, briefing.briefing_date, briefing.generated_at,
                        briefing.status, Jsonb(briefing.model_dump(mode="json")),
                    ),
                )
        return briefing

    def get(self, briefing_id: str) -> Briefing | None:
        with self.postgres.connection_factory() as connection:
            row = connection.execute(
                "SELECT record_json FROM briefings WHERE briefing_id=%s", (briefing_id,)
            ).fetchone()
        return self._parse(row[0]) if row else None

    def list(self, limit=20) -> list[Briefing]:
        with self.postgres.connection_factory() as connection:
            rows = connection.execute(
                "SELECT record_json FROM briefings ORDER BY generated_at DESC,briefing_id LIMIT %s",
                (limit,),
            ).fetchall()
        return [self._parse(row[0]) for row in rows]

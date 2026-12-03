from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from app.finsight.models import EvaluationRecord


SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluation_reviews (
    review_id TEXT PRIMARY KEY,
    news_id TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    guidelines_version TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evaluation_reviews_news ON evaluation_reviews(news_id,reviewed_at,review_id);
CREATE TABLE IF NOT EXISTS evaluation_current (
    news_id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES evaluation_reviews(review_id) ON DELETE CASCADE,
    content_hash TEXT NOT NULL,
    record_json TEXT NOT NULL
);
"""


class EvaluationRepository:
    def __init__(self, database_path: Path):
        self.database_path = Path(database_path)
        self._lock = threading.RLock()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=5)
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

    def save(self, record: EvaluationRecord) -> EvaluationRecord:
        if record.review.reviewed_at is None or record.review.reviewer is None:
            raise ValueError("人工评审必须包含评审人和实际评审时间")
        review_id = uuid4().hex
        with self._lock, self._connection() as connection:
            history_count = connection.execute(
                "SELECT COUNT(*) FROM evaluation_reviews WHERE news_id=?", (record.news_id,)
            ).fetchone()[0] + 1
            saved = record.model_copy(update={"history_count": history_count})
            connection.execute(
                "INSERT INTO evaluation_reviews "
                "(review_id,news_id,content_hash,status,reviewer,reviewed_at,guidelines_version,record_json) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    review_id, saved.news_id, saved.content_hash, saved.review.status,
                    saved.review.reviewer, saved.review.reviewed_at.isoformat(),
                    saved.review.guidelines_version, saved.model_dump_json(),
                ),
            )
            connection.execute(
                "INSERT INTO evaluation_current (news_id,review_id,content_hash,record_json) VALUES (?,?,?,?) "
                "ON CONFLICT(news_id) DO UPDATE SET review_id=excluded.review_id,"
                "content_hash=excluded.content_hash,record_json=excluded.record_json",
                (saved.news_id, review_id, saved.content_hash, saved.model_dump_json()),
            )
        return saved

    def current_map(self) -> dict[str, EvaluationRecord]:
        with self._connection() as connection:
            rows = connection.execute("SELECT record_json FROM evaluation_current").fetchall()
        records = [EvaluationRecord.model_validate_json(row["record_json"]) for row in rows]
        return {record.news_id: record for record in records}

    def history(self, news_id: str) -> list[EvaluationRecord]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM evaluation_reviews WHERE news_id=? ORDER BY reviewed_at,review_id",
                (news_id,),
            ).fetchall()
        return [EvaluationRecord.model_validate_json(row["record_json"]) for row in rows]

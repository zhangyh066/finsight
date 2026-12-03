from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.finsight.briefing_store import BriefingRepository, PostgresBriefingRepository
from app.finsight.models import Briefing, BriefingCoverage
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 3, 2, 0, tzinfo=timezone.utc)


def briefing(status="partial", generated_at=NOW):
    return Briefing(
        briefing_id="briefing:" + "a" * 24,
        briefing_date="2026-12-03",
        generated_at=generated_at,
        status=status,
        sections=[],
        evidence=[],
        coverage=BriefingCoverage(
            news_count=0,
            feed_counts={},
            with_content_count=0,
            excerpt_count=0,
            confirmed_event_count=0,
            needs_review_candidate_count=0,
            earliest_published_at=None,
            latest_published_at=None,
        ),
        limitations=[],
    )


class Result:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self):
        self.rows = {}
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
        if sql.startswith("INSERT INTO briefings"):
            self.rows[parameters[0]] = (
                parameters[0], parameters[1], parameters[2], parameters[3], parameters[4].obj,
            )
            return Result()
        if sql.startswith("SELECT record_json FROM briefings WHERE briefing_id="):
            row = self.rows.get(parameters[0])
            return Result([(row[4],)] if row else [])
        if sql.startswith("SELECT record_json FROM briefings ORDER BY"):
            rows = sorted(self.rows.values(), key=lambda row: (row[2], row[0]), reverse=True)
            return Result([(row[4],) for row in rows[:parameters[0]]])
        return Result()


def test_postgres_briefing_matches_sqlite_repository_contract(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    sqlite = BriefingRepository(store)
    connection = Connection()
    postgres = PostgresBriefingRepository(store, "postgresql://unused", lambda: connection)
    record = briefing()
    assert sqlite.save(record) == postgres.save(record) == record
    assert sqlite.get(record.briefing_id) == postgres.get(record.briefing_id)
    assert sqlite.list() == postgres.list()
    updated = briefing(status="available", generated_at=NOW + timedelta(minutes=1))
    sqlite.save(updated)
    postgres.save(updated)
    assert postgres.get(record.briefing_id).status == "available"
    assert postgres.list()[0].generated_at == updated.generated_at
    assert sqlite.backend == "sqlite"
    assert postgres.backend == "postgres"


def test_postgres_briefing_missing_and_json_text(tmp_path):
    connection = Connection()
    repository = PostgresBriefingRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        "postgresql://unused",
        lambda: connection,
    )
    assert repository.get("briefing:missing") is None
    assert repository.list() == []
    record = briefing()
    connection.rows[record.briefing_id] = (
        record.briefing_id, record.briefing_date, record.generated_at,
        record.status, record.model_dump_json(),
    )
    assert repository.get(record.briefing_id) == record


def test_postgres_briefing_initializes_business_schema(tmp_path):
    connection = Connection()
    PostgresBriefingRepository(
        SQLiteFinSightStore(tmp_path / "finsight.db"),
        "postgresql://unused",
        lambda: connection,
    )
    assert any("CREATE TABLE IF NOT EXISTS briefings" in sql for sql, _ in connection.calls)
    assert any("CREATE EXTENSION IF NOT EXISTS vector" in sql for sql, _ in connection.calls)

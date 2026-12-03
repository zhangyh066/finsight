from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from app.finsight.models import SchedulerRunResult
from app.finsight.scheduler import FinSightScheduler
from app.finsight.scheduler_store import PostgresSchedulerRepository, SchedulerRepository


NOW = datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc)


def batch(status="running", finished_at=None):
    return SchedulerRunResult(
        run_id="schedule:postgres-test",
        trigger="manual",
        started_at=NOW,
        finished_at=finished_at,
        status=status,
        feed_count=3,
        collection_count=0 if status == "running" else 3,
        unchanged_count=0 if status == "running" else 230,
        duration_ms=0 if status == "running" else 1000,
    )


class Result:
    def __init__(self, row=None, rowcount=0):
        self.row = row
        self.rowcount = rowcount

    def fetchone(self):
        return self.row


class Connection:
    def __init__(self, initial=None):
        self.state = initial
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
        if sql.startswith("INSERT INTO scheduler_state"):
            run_count = self.state[0] + 1 if self.state else 1
            self.state = (run_count, parameters[0].obj)
            return Result(rowcount=1)
        if sql.startswith("UPDATE scheduler_state"):
            if self.state is None:
                return Result(rowcount=0)
            self.state = (self.state[0], parameters[0].obj)
            return Result(rowcount=1)
        if sql.startswith("SELECT run_count,last_run_json FROM scheduler_state"):
            return Result(row=self.state)
        return Result()


def test_postgres_scheduler_matches_sqlite_repository_contract(tmp_path):
    sqlite = SchedulerRepository(tmp_path / "finsight.db")
    connection = Connection()
    postgres = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: connection,
    )
    running = batch()
    sqlite.begin(running)
    postgres.begin(running)
    assert sqlite.snapshot() == postgres.snapshot()

    finished = batch(status="available", finished_at=NOW + timedelta(seconds=1))
    assert sqlite.finish(finished) == postgres.finish(finished) == finished
    sqlite_count, sqlite_last = sqlite.snapshot()
    postgres_count, postgres_last = postgres.snapshot()
    assert sqlite_count == postgres_count == 1
    assert sqlite_last == postgres_last == finished
    assert any(
        "run_count=scheduler_state.run_count+1" in sql
        for sql, _ in connection.calls
    )


def test_postgres_begin_atomically_increments_existing_count():
    old = batch(status="available", finished_at=NOW)
    connection = Connection(initial=(2, old.model_dump(mode="json")))
    repository = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: connection,
    )
    repository.begin(batch())
    count, last = repository.snapshot()
    assert count == 3
    assert last.status == "running"


def test_postgres_finish_requires_existing_state():
    repository = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: Connection(),
    )
    with pytest.raises(RuntimeError, match="尚未初始化"):
        repository.finish(batch(status="available", finished_at=NOW))


def test_postgres_snapshot_supports_json_text_and_empty_state():
    empty = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: Connection(),
    )
    assert empty.snapshot() == (0, None)
    connection = Connection(initial=(4, batch(status="available", finished_at=NOW).model_dump_json()))
    repository = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: connection,
    )
    count, last = repository.snapshot()
    assert count == 4
    assert last.status == "available"


def test_scheduler_status_exposes_postgres_storage_backend():
    repository = PostgresSchedulerRepository(
        "postgresql://unused", connection_factory=lambda: Connection(),
    )
    status = FinSightScheduler(ingestion=None, repository=repository).status()
    assert status.storage_backend == "postgres"
    assert status.run_count == 0

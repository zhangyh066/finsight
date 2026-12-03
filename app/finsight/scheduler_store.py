from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from psycopg.types.json import Jsonb

from app.finsight.models import SchedulerRunResult
from app.finsight.pgvector_store import PgVectorNewsStore


SCHEMA = """
CREATE TABLE IF NOT EXISTS scheduler_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    run_count INTEGER NOT NULL DEFAULT 0,
    last_run_json TEXT
);
"""


class SchedulerRepository:
    backend = "sqlite"

    def __init__(self, database_path: Path):
        self.database_path = Path(database_path)
        self._lock = threading.RLock()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as connection:
            connection.executescript(SCHEMA)

    @contextmanager
    def _connection(self):
        connection = sqlite3.connect(self.database_path, timeout=5)
        try:
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA journal_mode=WAL")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def begin(self, run: SchedulerRunResult) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "INSERT INTO scheduler_state (singleton,run_count,last_run_json) VALUES (1,1,?) "
                "ON CONFLICT(singleton) DO UPDATE SET run_count=run_count+1,"
                "last_run_json=excluded.last_run_json",
                (run.model_dump_json(),),
            )

    def finish(self, run: SchedulerRunResult) -> SchedulerRunResult:
        with self._lock, self._connection() as connection:
            connection.execute(
                "UPDATE scheduler_state SET last_run_json=? WHERE singleton=1",
                (run.model_dump_json(),),
            )
        return run

    def snapshot(self) -> tuple[int, SchedulerRunResult | None]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT run_count,last_run_json FROM scheduler_state WHERE singleton=1"
            ).fetchone()
        if row is None:
            return 0, None
        return row[0], SchedulerRunResult.model_validate_json(row[1]) if row[1] else None


class PostgresSchedulerRepository:
    backend = "postgres"

    def __init__(self, dsn: str, connection_factory=None):
        self.postgres = PgVectorNewsStore(dsn, connection_factory)
        self.postgres.initialize()

    def begin(self, run: SchedulerRunResult) -> None:
        with self.postgres.connection_factory() as connection:
            with connection.transaction():
                connection.execute(
                    "INSERT INTO scheduler_state (singleton,run_count,last_run_json) VALUES (1,1,%s) "
                    "ON CONFLICT(singleton) DO UPDATE SET run_count=scheduler_state.run_count+1,"
                    "last_run_json=excluded.last_run_json",
                    (Jsonb(run.model_dump(mode="json")),),
                )

    def finish(self, run: SchedulerRunResult) -> SchedulerRunResult:
        with self.postgres.connection_factory() as connection:
            with connection.transaction():
                cursor = connection.execute(
                    "UPDATE scheduler_state SET last_run_json=%s WHERE singleton=1",
                    (Jsonb(run.model_dump(mode="json")),),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError("调度状态尚未初始化，不能完成批次")
        return run

    def snapshot(self) -> tuple[int, SchedulerRunResult | None]:
        with self.postgres.connection_factory() as connection:
            row = connection.execute(
                "SELECT run_count,last_run_json FROM scheduler_state WHERE singleton=1"
            ).fetchone()
        if row is None:
            return 0, None
        if row[1] is None:
            return row[0], None
        last_run = (
            SchedulerRunResult.model_validate_json(row[1])
            if isinstance(row[1], str)
            else SchedulerRunResult.model_validate(row[1])
        )
        return row[0], last_run

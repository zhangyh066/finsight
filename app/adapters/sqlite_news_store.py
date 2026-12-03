from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.adapters.errors import AdapterError
from app.schemas import EventStatus, NewsRecord
from app.services.deduplication import content_fingerprint


SCHEMA = """
CREATE TABLE IF NOT EXISTS materials (
    news_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    stock_code TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    publisher TEXT NOT NULL,
    published_at TEXT NOT NULL,
    published_at_precision TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    original_url TEXT NOT NULL,
    access_basis TEXT NOT NULL,
    content_rights TEXT NOT NULL,
    source_independence TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    verification_notes TEXT,
    source_group_id TEXT,
    duplicate_of TEXT,
    event_id TEXT,
    content_scope TEXT NOT NULL,
    collection_method TEXT NOT NULL,
    content_hash TEXT,
    origin_publisher TEXT,
    syndication_of TEXT,
    document_type TEXT,
    document_id TEXT,
    case_number TEXT,
    reporting_period TEXT,
    record_json TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_materials_company ON materials(company_id);
CREATE INDEX IF NOT EXISTS idx_materials_event ON materials(event_id);
CREATE INDEX IF NOT EXISTS idx_materials_source_group ON materials(source_group_id);
CREATE INDEX IF NOT EXISTS idx_materials_content_hash ON materials(content_hash);

CREATE TABLE IF NOT EXISTS material_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_id TEXT NOT NULL REFERENCES materials(news_id) ON DELETE CASCADE,
    revision_reason TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    record_json TEXT NOT NULL,
    revised_at TEXT NOT NULL,
    UNIQUE(news_id, record_hash)
);

CREATE TABLE IF NOT EXISTS analysis_results (
    news_id TEXT NOT NULL REFERENCES materials(news_id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    request_id TEXT NOT NULL,
    analysis_id TEXT NOT NULL,
    result_json TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    PRIMARY KEY(news_id, task, request_id)
);

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    status TEXT NOT NULL,
    first_published_at TEXT,
    last_updated_at TEXT,
    created_at TEXT NOT NULL,
    verification_notes TEXT
);

CREATE TABLE IF NOT EXISTS event_members (
    event_id TEXT NOT NULL REFERENCES events(event_id) ON DELETE CASCADE,
    news_id TEXT NOT NULL REFERENCES materials(news_id) ON DELETE CASCADE,
    member_status TEXT NOT NULL,
    verification_notes TEXT,
    PRIMARY KEY(event_id, news_id)
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    source_hash TEXT PRIMARY KEY,
    migration_name TEXT NOT NULL,
    source_records INTEGER NOT NULL,
    migrated_records INTEGER NOT NULL,
    skipped_records INTEGER NOT NULL,
    migrated_at TEXT NOT NULL
);
"""


class SQLiteNewsStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        self._lock = threading.RLock()
        try:
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connection() as connection:
                connection.executescript(SCHEMA)
                event_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(events)").fetchall()
                }
                if "verification_notes" not in event_columns:
                    connection.execute("ALTER TABLE events ADD COLUMN verification_notes TEXT")
        except sqlite3.Error as exc:
            raise AdapterError("SQLiteNewsStore", "initialization_failed", "无法初始化平台 SQLite 数据库") from exc

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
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

    @staticmethod
    def _record_hash(record_json: str) -> str:
        return hashlib.sha256(record_json.encode("utf-8")).hexdigest()

    @staticmethod
    def _values(record: NewsRecord) -> dict:
        article = record.article
        return {
            "news_id": article.news_id,
            "company_id": article.company_id,
            "stock_code": article.stock_code,
            "source_name": article.source_name,
            "source_type": article.source_type.value,
            "publisher": article.publisher,
            "published_at": article.published_at.isoformat(),
            "published_at_precision": article.published_at_precision,
            "collected_at": article.collected_at.isoformat(),
            "original_url": str(article.original_url),
            "access_basis": article.access_basis.value,
            "content_rights": article.content_rights.value,
            "source_independence": article.source_independence.value,
            "verification_status": article.verification_status.value,
            "verification_notes": article.verification_notes,
            "source_group_id": article.source_group_id,
            "duplicate_of": article.duplicate_of,
            "event_id": article.event_id,
            "content_scope": article.content_scope.value,
            "collection_method": article.collection_method.value,
            "content_hash": article.content_hash,
            "origin_publisher": article.origin_publisher,
            "syndication_of": article.syndication_of,
            "document_type": article.document_type,
            "document_id": article.document_id,
            "case_number": article.case_number,
            "reporting_period": article.reporting_period,
            "record_json": record.model_dump_json(),
            "saved_at": record.saved_at.isoformat(),
        }

    def save(self, record: NewsRecord) -> None:
        with self._lock:
            try:
                with self._connection() as connection:
                    prepared = self._prepare_record(connection, record)
                    self._write_record(connection, prepared, "save")
                    self._rebuild_duplicates(connection, prepared.article.company_id)
            except sqlite3.Error as exc:
                raise AdapterError("SQLiteNewsStore", "write_failed", "无法保存平台材料与分析结果") from exc

    @staticmethod
    def _prepare_record(connection: sqlite3.Connection, record: NewsRecord) -> NewsRecord:
        article = record.article
        fingerprint = article.content_hash or content_fingerprint(article.text)
        duplicate = connection.execute(
            "SELECT news_id FROM materials "
            "WHERE company_id=? AND content_hash=? AND news_id<>? "
            "ORDER BY collected_at, news_id LIMIT 1",
            (article.company_id, fingerprint, article.news_id),
        ).fetchone()
        updated = article.model_copy(update={
            "content_hash": fingerprint,
            "duplicate_of": duplicate["news_id"] if duplicate else None,
        })
        return record.model_copy(update={"article": updated})

    def _write_record(self, connection: sqlite3.Connection, record: NewsRecord, reason: str) -> str:
        values = self._values(record)
        existing = connection.execute(
            "SELECT record_json FROM materials WHERE news_id=?",
            (record.article.news_id,),
        ).fetchone()
        if existing and existing["record_json"] == values["record_json"]:
            return "unchanged"
        if existing:
            self._insert_revision(connection, record.article.news_id, existing["record_json"], "superseded")
        columns = list(values)
        assignments = ",".join(f"{column}=excluded.{column}" for column in columns if column != "news_id")
        connection.execute(
            f"INSERT INTO materials ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) "
            f"ON CONFLICT(news_id) DO UPDATE SET {assignments}",
            [values[column] for column in columns],
        )
        self._insert_revision(connection, record.article.news_id, values["record_json"], reason)
        self._write_analysis(connection, record)
        return "updated" if existing else "inserted"

    def _insert_revision(
        self,
        connection: sqlite3.Connection,
        news_id: str,
        record_json: str,
        reason: str,
    ) -> None:
        record = NewsRecord.model_validate_json(record_json)
        connection.execute(
            "INSERT OR IGNORE INTO material_revisions "
            "(news_id, revision_reason, record_hash, record_json, revised_at) VALUES (?,?,?,?,?)",
            (news_id, reason, self._record_hash(record_json), record_json, record.saved_at.isoformat()),
        )

    @staticmethod
    def _write_analysis(connection: sqlite3.Connection, record: NewsRecord) -> None:
        analysis = record.analysis
        results = {
            "emotion": analysis.emotion,
            "newscat": analysis.news_category,
            "entity": analysis.entity,
        }
        for task, result in results.items():
            connection.execute(
                "INSERT OR IGNORE INTO analysis_results "
                "(news_id, task, request_id, analysis_id, result_json, retrieved_at) VALUES (?,?,?,?,?,?)",
                (
                    record.article.news_id,
                    task,
                    result.request_id,
                    analysis.analysis_id,
                    json.dumps(result.raw_response, ensure_ascii=False),
                    analysis.retrieved_at.isoformat(),
                ),
            )

    def get(self, news_id: str) -> NewsRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT record_json FROM materials WHERE news_id=?", (news_id,)
            ).fetchone()
        return NewsRecord.model_validate_json(row["record_json"]) if row else None

    def list(self, company_id: str | None = None) -> list[NewsRecord]:
        query = "SELECT record_json FROM materials"
        parameters: tuple = ()
        if company_id is not None:
            query += " WHERE company_id=?"
            parameters = (company_id,)
        query += " ORDER BY published_at DESC, news_id"
        try:
            with self._connection() as connection:
                rows = connection.execute(query, parameters).fetchall()
            return [NewsRecord.model_validate_json(row["record_json"]) for row in rows]
        except (sqlite3.Error, ValueError) as exc:
            raise AdapterError("SQLiteNewsStore", "read_failed", "无法读取平台材料") from exc

    def _rebuild_duplicates(self, connection: sqlite3.Connection, company_id: str) -> dict[str, int]:
        rows = connection.execute(
            "SELECT record_json FROM materials WHERE company_id=? ORDER BY collected_at, news_id",
            (company_id,),
        ).fetchall()
        records = [NewsRecord.model_validate_json(row["record_json"]) for row in rows]
        grouped: dict[str, list[NewsRecord]] = {}
        for record in records:
            fingerprint = record.article.content_hash or content_fingerprint(record.article.text)
            grouped.setdefault(fingerprint, []).append(record)
        duplicate_groups = 0
        duplicate_records = 0
        updated_records = 0
        for group in grouped.values():
            group.sort(key=lambda item: (item.article.collected_at, item.article.news_id))
            representative = group[0].article.news_id
            if len(group) > 1:
                duplicate_groups += 1
            for index, record in enumerate(group):
                expected = None if index == 0 else representative
                duplicate_records += int(expected is not None)
                if (
                    record.article.content_hash != content_fingerprint(record.article.text)
                    or record.article.duplicate_of != expected
                ):
                    updated = record.model_copy(update={
                        "article": record.article.model_copy(update={
                            "content_hash": content_fingerprint(record.article.text),
                            "duplicate_of": expected,
                        })
                    })
                    self._write_record(connection, updated, "content_deduplication")
                    updated_records += 1
        return {
            "duplicate_groups": duplicate_groups,
            "duplicate_records": duplicate_records,
            "updated_records": updated_records,
        }

    def rebuild_all_duplicates(self) -> dict[str, int]:
        with self._lock:
            with self._connection() as connection:
                company_ids = [
                    row["company_id"]
                    for row in connection.execute("SELECT DISTINCT company_id FROM materials").fetchall()
                ]
                totals = {"companies": 0, "duplicate_groups": 0, "duplicate_records": 0, "updated_records": 0}
                for company_id in company_ids:
                    result = self._rebuild_duplicates(connection, company_id)
                    totals["companies"] += 1
                    for key in ("duplicate_groups", "duplicate_records", "updated_records"):
                        totals[key] += result[key]
                return totals

    def assign_event(
        self,
        event_id: str,
        status: EventStatus,
        records: list[NewsRecord],
        verification_notes: str,
    ) -> None:
        if not records:
            raise ValueError("event records cannot be empty")
        company_ids = {record.article.company_id for record in records}
        if len(company_ids) != 1:
            raise AdapterError("EventService", "event_company_conflict", "同一事件的材料必须属于同一企业")
        company_id = company_ids.pop()
        with self._lock:
            try:
                with self._connection() as connection:
                    for record in records:
                        current = connection.execute(
                            "SELECT event_id FROM materials WHERE news_id=?",
                            (record.article.news_id,),
                        ).fetchone()
                        if current is None:
                            raise AdapterError("EventService", "material_not_found", "事件材料不存在")
                        if (
                            status == EventStatus.confirmed
                            and current["event_id"]
                            and current["event_id"] != event_id
                        ):
                            raise AdapterError("EventService", "event_membership_conflict", "材料已属于其他已确认事件")
                    first_published = min(record.article.published_at for record in records).isoformat()
                    last_updated = max(record.saved_at for record in records).isoformat()
                    connection.execute(
                        "INSERT INTO events "
                        "(event_id, company_id, status, first_published_at, last_updated_at, created_at, verification_notes) "
                        "VALUES (?,?,?,?,?,datetime('now'),?) "
                        "ON CONFLICT(event_id) DO UPDATE SET status=excluded.status, "
                        "first_published_at=excluded.first_published_at, last_updated_at=excluded.last_updated_at, "
                        "verification_notes=excluded.verification_notes",
                        (event_id, company_id, status.value, first_published, last_updated, verification_notes),
                    )
                    connection.execute("DELETE FROM event_members WHERE event_id=?", (event_id,))
                    for record in records:
                        connection.execute(
                            "INSERT INTO event_members (event_id, news_id, member_status, verification_notes) "
                            "VALUES (?,?,?,?)",
                            (event_id, record.article.news_id, status.value, verification_notes),
                        )
                        if status == EventStatus.confirmed and record.article.event_id != event_id:
                            updated = record.model_copy(update={
                                "article": record.article.model_copy(update={"event_id": event_id})
                            })
                            self._write_record(connection, updated, "event_confirmation")
            except sqlite3.Error as exc:
                raise AdapterError("EventService", "event_write_failed", "无法保存事件关联") from exc

    def list_event_rows(self, company_id: str | None = None) -> list[dict]:
        query = (
            "SELECT e.event_id, e.company_id, e.status, e.first_published_at, "
            "e.last_updated_at, e.verification_notes, m.news_id "
            "FROM events e LEFT JOIN event_members m ON e.event_id=m.event_id"
        )
        parameters: tuple = ()
        if company_id is not None:
            query += " WHERE e.company_id=?"
            parameters = (company_id,)
        query += " ORDER BY e.first_published_at, e.event_id, m.news_id"
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        grouped = {}
        for row in rows:
            event = grouped.setdefault(row["event_id"], {
                "event_id": row["event_id"],
                "company_id": row["company_id"],
                "status": row["status"],
                "first_published_at": row["first_published_at"],
                "last_updated_at": row["last_updated_at"],
                "verification_notes": row["verification_notes"],
                "material_ids": [],
            })
            if row["news_id"]:
                event["material_ids"].append(row["news_id"])
        return list(grouped.values())

    def import_legacy(self, records: list[NewsRecord], source_hash: str) -> dict[str, int | str]:
        with self._lock:
            try:
                with self._connection() as connection:
                    existing_migration = connection.execute(
                        "SELECT source_records, migrated_records, skipped_records FROM schema_migrations WHERE source_hash=?",
                        (source_hash,),
                    ).fetchone()
                    if existing_migration:
                        return {
                            "status": "already_current",
                            "source_records": existing_migration["source_records"],
                            "migrated_records": existing_migration["migrated_records"],
                            "skipped_records": existing_migration["skipped_records"],
                            "database_records": self._count(connection, "materials"),
                        }
                    migrated = 0
                    skipped = 0
                    prepared_records = [self._prepare_record(connection, record) for record in records]
                    for record in prepared_records:
                        existing = connection.execute(
                            "SELECT record_json FROM materials WHERE news_id=?",
                            (record.article.news_id,),
                        ).fetchone()
                        expected_json = record.model_dump_json()
                        if existing:
                            if existing["record_json"] != expected_json:
                                raise AdapterError(
                                    "SQLiteNewsStore",
                                    "migration_conflict",
                                    f"材料 {record.article.news_id} 与数据库现有记录冲突",
                                )
                            skipped += 1
                            continue
                        self._write_record(connection, record, "legacy_jsonl_import")
                        migrated += 1
                    for company_id in {record.article.company_id for record in prepared_records}:
                        self._rebuild_duplicates(connection, company_id)
                    for record in prepared_records:
                        stored = connection.execute(
                            "SELECT record_json FROM materials WHERE news_id=?",
                            (record.article.news_id,),
                        ).fetchone()
                        if stored is None:
                            raise AdapterError(
                                "SQLiteNewsStore",
                                "migration_verification_failed",
                                f"材料 {record.article.news_id} 迁移后校验失败",
                            )
                        migrated_record = NewsRecord.model_validate_json(stored["record_json"])
                        if (
                            migrated_record.article.text != record.article.text
                            or migrated_record.article.content_hash != record.article.content_hash
                            or migrated_record.analysis.emotion.request_id != record.analysis.emotion.request_id
                            or migrated_record.analysis.news_category.request_id != record.analysis.news_category.request_id
                            or migrated_record.analysis.entity.request_id != record.analysis.entity.request_id
                        ):
                            raise AdapterError(
                                "SQLiteNewsStore",
                                "migration_verification_failed",
                                f"材料 {record.article.news_id} 迁移后内容校验失败",
                            )
                    connection.execute(
                        "INSERT INTO schema_migrations "
                        "(source_hash, migration_name, source_records, migrated_records, skipped_records, migrated_at) "
                        "VALUES (?,?,?,?,?,datetime('now'))",
                        (source_hash, "jsonl_news_v3", len(records), migrated, skipped),
                    )
                    return {
                        "status": "completed",
                        "source_records": len(records),
                        "migrated_records": migrated,
                        "skipped_records": skipped,
                        "database_records": self._count(connection, "materials"),
                    }
            except sqlite3.Error as exc:
                raise AdapterError("SQLiteNewsStore", "migration_failed", "JSONL 到 SQLite 迁移失败") from exc

    def migration_status(self, source_hash: str) -> dict[str, int] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT source_records, migrated_records, skipped_records FROM schema_migrations WHERE source_hash=?",
                (source_hash,),
            ).fetchone()
        return dict(row) if row else None

    def counts(self) -> dict[str, int]:
        with self._connection() as connection:
            return {
                "materials": self._count(connection, "materials"),
                "revisions": self._count(connection, "material_revisions"),
                "analysis_results": self._count(connection, "analysis_results"),
                "migrations": self._count(connection, "schema_migrations"),
            }

    @staticmethod
    def _count(connection: sqlite3.Connection, table: str) -> int:
        if table not in {"materials", "material_revisions", "analysis_results", "schema_migrations"}:
            raise ValueError("unsupported table")
        return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

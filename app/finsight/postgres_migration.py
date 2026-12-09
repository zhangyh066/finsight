import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.finsight.persistence import decode_json, postgres_write
from app.finsight.postgres_business import IDENTITY_TABLES, TABLE_SPECS, TableSpec
from app.finsight.pgvector_store import PgVectorNewsStore


class PostgresBusinessMigration:
    def __init__(self, database_path: Path, postgres: PgVectorNewsStore, skip_tables=None):
        self.database_path = Path(database_path)
        self.postgres = postgres
        known_tables = {spec.name for spec in TABLE_SPECS}
        self.skip_tables = frozenset(skip_tables or ())
        unknown = self.skip_tables - known_tables
        if unknown:
            raise ValueError(f"不能跳过未登记业务表：{', '.join(sorted(unknown))}")
        self.table_specs = tuple(spec for spec in TABLE_SPECS if spec.name not in self.skip_tables)

    def _read_source(self):
        uri = f"file:{self.database_path.resolve().as_posix()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            source_tables = {
                row[0] for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            }
            expected = {spec.name for spec in TABLE_SPECS}
            unknown = sorted(source_tables - expected)
            if unknown:
                raise RuntimeError(f"SQLite 存在未登记业务表，禁止遗漏迁移：{', '.join(unknown)}")
            rows_by_table = {}
            for spec in TABLE_SPECS:
                if spec.name not in source_tables:
                    rows_by_table[spec.name] = []
                    continue
                columns = ",".join(spec.columns)
                order = ",".join(spec.primary_key)
                rows = connection.execute(
                    f"SELECT {columns} FROM {spec.name} ORDER BY {order}"
                ).fetchall()
                rows_by_table[spec.name] = [dict(row) for row in rows]
            connection.execute("COMMIT")
            return source_tables, rows_by_table
        finally:
            connection.close()

    @staticmethod
    def _insert(connection, spec: TableSpec, rows):
        columns = ",".join(spec.columns)
        placeholders = ",".join(["%s"] * len(spec.columns))
        conflict = ",".join(spec.primary_key)
        updates = [column for column in spec.columns if column not in spec.primary_key]
        action = "DO NOTHING" if not updates else "DO UPDATE SET " + ",".join(
            f"{column}=excluded.{column}" for column in updates
        )
        sql = (
            f"INSERT INTO {spec.name} ({columns}) VALUES ({placeholders}) "
            f"ON CONFLICT ({conflict}) {action}"
        )
        for row in rows:
            parameters = tuple(row[column] for column in spec.columns)
            connection.execute(sql, parameters)
        if spec.name in IDENTITY_TABLES:
            connection.execute(
                f"SELECT setval(pg_get_serial_sequence('{spec.name}','id'),"
                f"COALESCE((SELECT MAX(id) FROM {spec.name}),1),"
                f"EXISTS(SELECT 1 FROM {spec.name}))"
            )

    @staticmethod
    def _value(spec: TableSpec, column: str, value):
        if value is None:
            return None
        if column in spec.json_columns:
            return json.loads(value) if isinstance(value, str) else value
        if column in spec.timestamp_columns:
            parsed = value if isinstance(value, datetime) else datetime.fromisoformat(value)
            if parsed.utcoffset() is None:
                raise RuntimeError(f"{spec.name}.{column} 缺少时区，禁止迁移")
            return parsed.astimezone(timezone.utc).isoformat()
        return value

    @classmethod
    def _rows(cls, spec: TableSpec, rows):
        return [
            [cls._value(spec, column, row[column]) for column in spec.columns]
            for row in rows
        ]

    @classmethod
    def _digest(cls, rows):
        serialized = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _verify(self, connection, spec: TableSpec, source_rows):
        columns = ",".join(spec.columns)
        order = ",".join(spec.primary_key)
        target_rows = [
            dict(zip(spec.columns, row))
            for row in connection.execute(
                f"SELECT {columns} FROM {spec.name} ORDER BY {order}"
            ).fetchall()
        ]
        if len(source_rows) != len(target_rows):
            raise RuntimeError(
                f"{spec.name} 行数不一致：SQLite={len(source_rows)}，PostgreSQL={len(target_rows)}"
            )
        source = self._rows(spec, source_rows)
        target = self._rows(spec, target_rows)
        if source != target:
            mismatch = next(
                (index for index, pair in enumerate(zip(source, target)) if pair[0] != pair[1]),
                0,
            )
            raise RuntimeError(f"{spec.name} 第 {mismatch + 1} 行内容不一致，迁移已回滚")
        return {
            "rows": len(source),
            "sha256": self._digest(source),
            "verification": "exact_ordered_rows",
        }

    @staticmethod
    def _guard_scheduler_state(connection, source_rows):
        if not source_rows:
            return
        target = connection.execute(
            "SELECT run_count,last_run_json FROM scheduler_state WHERE singleton=1"
        ).fetchone()
        if target is None:
            return
        source = source_rows[0]
        source_payload = json.loads(source["last_run_json"]) if source["last_run_json"] else {}
        target_payload = decode_json(target[1]) or {}
        if target[0] >= source["run_count"] and target_payload.get("run_id") != source_payload.get("run_id"):
            raise RuntimeError(
                "PostgreSQL 调度状态较新或已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_SCHEDULER_STORE=postgres"
            )

    @staticmethod
    def _guard_briefings(connection, source_rows):
        target_rows = connection.execute(
            "SELECT briefing_id,generated_at,record_json FROM briefings"
        ).fetchall()
        source_by_id = {row["briefing_id"]: row for row in source_rows}
        target_by_id = {row[0]: row for row in target_rows}
        if set(target_by_id) - set(source_by_id):
            raise RuntimeError(
                "PostgreSQL 简报状态较新或已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_BRIEFING_STORE=postgres"
            )
        for briefing_id, source in source_by_id.items():
            target = target_by_id.get(briefing_id)
            if target is None:
                continue
            source_payload = json.loads(source["record_json"])
            target_payload = decode_json(target[2])
            target_generated = target[1] if isinstance(target[1], datetime) else datetime.fromisoformat(target[1])
            source_generated = datetime.fromisoformat(source["generated_at"])
            if target_generated > source_generated and target_payload != source_payload:
                raise RuntimeError(
                    "PostgreSQL 简报状态较新或已分叉，禁止用 SQLite 覆盖；"
                    "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_BRIEFING_STORE=postgres"
                )

    @staticmethod
    def _guard_agent_state(connection, session_rows, log_rows, conversation_rows):
        target_sessions = connection.execute(
            "SELECT session_id,record_json FROM agent_sessions"
        ).fetchall()
        source_by_id = {row["session_id"]: row for row in session_rows}
        target_by_id = {row[0]: row for row in target_sessions}
        if set(target_by_id) - set(source_by_id):
            raise RuntimeError(
                "PostgreSQL Agent 会话或工具日志已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_AGENT_STORE=postgres"
            )
        for session_id, source in source_by_id.items():
            target = target_by_id.get(session_id)
            if target is None:
                continue
            source_payload = json.loads(source["record_json"])
            target_payload = decode_json(target[1])
            if source_payload != target_payload:
                raise RuntimeError(
                    "PostgreSQL Agent 会话或工具日志已分叉，禁止用 SQLite 覆盖；"
                    "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_AGENT_STORE=postgres"
                )
        target_log_ids = {
            row[0] for row in connection.execute("SELECT id FROM agent_tool_logs").fetchall()
        }
        source_log_ids = {row["id"] for row in log_rows}
        if target_log_ids - source_log_ids:
            raise RuntimeError(
                "PostgreSQL Agent 会话或工具日志已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_AGENT_STORE=postgres"
            )
        target_conversation_ids = {
            row[0] for row in connection.execute(
                "SELECT conversation_id FROM agent_conversations"
            ).fetchall()
        }
        source_conversation_ids = {row["conversation_id"] for row in conversation_rows}
        if target_conversation_ids - source_conversation_ids:
            raise RuntimeError(
                "PostgreSQL Agent 对话状态已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_AGENT_STORE=postgres"
            )

    @staticmethod
    def _guard_topics(connection, definition_rows, assignment_rows, run_rows):
        target_definitions = connection.execute("SELECT topic_id,definition_json FROM topics").fetchall()
        source_by_id = {row["topic_id"]: row for row in definition_rows}
        target_by_id = {row[0]: row for row in target_definitions}
        if set(target_by_id) - set(source_by_id):
            raise RuntimeError(
                "PostgreSQL 主题定义、关联或构建批次已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_TOPIC_STORE=postgres"
            )
        for topic_id, source in source_by_id.items():
            target = target_by_id.get(topic_id)
            if target is None:
                continue
            source_payload = json.loads(source["definition_json"])
            target_payload = decode_json(target[1])
            if source_payload != target_payload:
                raise RuntimeError(
                    "PostgreSQL 主题定义、关联或构建批次已分叉，禁止用 SQLite 覆盖；"
                    "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_TOPIC_STORE=postgres"
                )
        target_assignments = {
            tuple(row) for row in connection.execute(
                "SELECT news_id,topic_id,input_hash,match_version FROM news_topics"
            ).fetchall()
        }
        source_assignments = {
            (row["news_id"], row["topic_id"], row["input_hash"], row["match_version"])
            for row in assignment_rows
        }
        if target_assignments - source_assignments:
            raise RuntimeError(
                "PostgreSQL 主题定义、关联或构建批次已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_TOPIC_STORE=postgres"
            )
        target_runs = connection.execute("SELECT run_id,record_json FROM topic_runs").fetchall()
        source_run_by_id = {row["run_id"]: row for row in run_rows}
        target_run_by_id = {row[0]: row for row in target_runs}
        if set(target_run_by_id) - set(source_run_by_id):
            raise RuntimeError(
                "PostgreSQL 主题定义、关联或构建批次已分叉，禁止用 SQLite 覆盖；"
                "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_TOPIC_STORE=postgres"
            )
        for run_id, source in source_run_by_id.items():
            target = target_run_by_id.get(run_id)
            if target is None:
                continue
            source_payload = json.loads(source["record_json"])
            target_payload = decode_json(target[1])
            if source_payload != target_payload:
                raise RuntimeError(
                    "PostgreSQL 主题定义、关联或构建批次已分叉，禁止用 SQLite 覆盖；"
                    "若 PostgreSQL 是运行后端，请设置 FIP_FINSIGHT_TOPIC_STORE=postgres"
                )

    def migrate(self):
        source_tables, rows_by_table = self._read_source()
        self.postgres.initialize()
        with postgres_write(self.postgres) as connection:
            if "scheduler_state" not in self.skip_tables:
                self._guard_scheduler_state(connection, rows_by_table["scheduler_state"])
            if "briefings" not in self.skip_tables:
                self._guard_briefings(connection, rows_by_table["briefings"])
            if all(name not in self.skip_tables for name in (
                "agent_sessions", "agent_tool_logs", "agent_conversations"
            )):
                self._guard_agent_state(
                    connection,
                    rows_by_table["agent_sessions"],
                    rows_by_table["agent_tool_logs"],
                    rows_by_table["agent_conversations"],
                )
            if all(name not in self.skip_tables for name in ("topics", "news_topics", "topic_runs")):
                self._guard_topics(
                    connection,
                    rows_by_table["topics"],
                    rows_by_table["news_topics"],
                    rows_by_table["topic_runs"],
                )
            reports = {}
            for spec in self.table_specs:
                rows = rows_by_table[spec.name]
                self._insert(connection, spec, rows)
                reports[spec.name] = self._verify(connection, spec, rows)
                reports[spec.name]["source_table_present"] = spec.name in source_tables
        limitations = [
            "仅迁移 finsight.db；旧 platform.db 企业材料库不在本次范围。",
            "除明确切换的 Repository 外，API 业务运行时仍使用 SQLite。",
            "news_embeddings 和 index_metadata 由既有向量迁移脚本维护，不在本次行数合计中。",
        ]
        if self.skip_tables:
            limitations.append(
                f"跳过 PostgreSQL 运行时表：{', '.join(sorted(self.skip_tables))}，避免 SQLite 旧状态覆盖新状态。"
            )
        return {
            "status": "available",
            "scope": "finsight_business_tables",
            "source": str(self.database_path),
            "table_count": len(self.table_specs),
            "skipped_tables": sorted(self.skip_tables),
            "migrated_row_count": sum(report["rows"] for report in reports.values()),
            "tables": reports,
            "runtime_backend": "mixed" if self.skip_tables else "sqlite",
            "runtime_postgres_tables": sorted(self.skip_tables),
            "limitations": limitations,
        }

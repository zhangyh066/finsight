from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from app.finsight.models import (
    CandidateRun,
    EventCandidate,
    EventDetail,
    EventRecord,
    EventTimelineItem,
)
from app.schemas import utc_now


SCHEMA = """
CREATE TABLE IF NOT EXISTS event_candidates (
    candidate_id TEXT PRIMARY KEY,
    left_news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    right_news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    semantic_score REAL NOT NULL,
    title_similarity REAL NOT NULL,
    time_distance_days REAL NOT NULL,
    shared_terms_json TEXT NOT NULL,
    entity_signal TEXT NOT NULL,
    conflict_reasons_json TEXT NOT NULL,
    evidence_json TEXT NOT NULL,
    match_version TEXT NOT NULL,
    event_id TEXT,
    detected_at TEXT NOT NULL,
    reviewed_at TEXT,
    reviewer TEXT,
    verification_notes TEXT,
    UNIQUE(left_news_id,right_news_id,match_version)
);
CREATE INDEX IF NOT EXISTS idx_finsight_candidates_status ON event_candidates(status,semantic_score);
CREATE TABLE IF NOT EXISTS candidate_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finsight_events (
    event_id TEXT PRIMARY KEY,
    event_title TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL,
    first_seen_at TEXT,
    last_seen_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS finsight_event_members (
    event_id TEXT NOT NULL REFERENCES finsight_events(event_id) ON DELETE CASCADE,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    verification_notes TEXT,
    added_at TEXT NOT NULL,
    PRIMARY KEY(event_id,news_id)
);
CREATE TABLE IF NOT EXISTS finsight_event_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL REFERENCES finsight_events(event_id) ON DELETE CASCADE,
    record_json TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
"""


class EventError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class EventRepository:
    def __init__(self, news_store):
        self.news = news_store
        self._lock = news_store._lock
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

    def save_candidate(self, candidate: EventCandidate) -> bool:
        with self._lock, self._connection() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO event_candidates "
                "(candidate_id,left_news_id,right_news_id,status,semantic_score,title_similarity,"
                "time_distance_days,shared_terms_json,entity_signal,conflict_reasons_json,evidence_json,"
                "match_version,event_id,detected_at,reviewed_at,reviewer,verification_notes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    candidate.candidate_id, candidate.left_news_id, candidate.right_news_id,
                    candidate.status, candidate.semantic_score, candidate.title_similarity,
                    candidate.time_distance_days, json.dumps(candidate.shared_terms, ensure_ascii=False),
                    candidate.entity_signal, json.dumps(candidate.conflict_reasons, ensure_ascii=False),
                    json.dumps(candidate.evidence, ensure_ascii=False), candidate.match_version,
                    candidate.event_id, candidate.detected_at.isoformat(), None, None, None,
                ),
            )
            return cursor.rowcount == 1

    def _candidate(self, row) -> EventCandidate:
        left = self.news.get(row["left_news_id"])
        right = self.news.get(row["right_news_id"])
        if left is None or right is None:
            raise EventError("material_not_found", "候选关联的新闻已不存在")
        return EventCandidate(
            candidate_id=row["candidate_id"],
            left_news_id=left.news_id,
            right_news_id=right.news_id,
            left_title=left.title,
            right_title=right.title,
            left_url=left.original_url,
            right_url=right.original_url,
            left_feed_id=left.feed_id,
            right_feed_id=right.feed_id,
            left_published_at=left.published_at,
            right_published_at=right.published_at,
            status=row["status"],
            semantic_score=row["semantic_score"],
            title_similarity=row["title_similarity"],
            time_distance_days=row["time_distance_days"],
            shared_terms=json.loads(row["shared_terms_json"]),
            entity_signal=row["entity_signal"],
            conflict_reasons=json.loads(row["conflict_reasons_json"]),
            evidence=json.loads(row["evidence_json"]),
            match_version=row["match_version"],
            event_id=row["event_id"],
            detected_at=datetime.fromisoformat(row["detected_at"]),
            reviewed_at=datetime.fromisoformat(row["reviewed_at"]) if row["reviewed_at"] else None,
            reviewer=row["reviewer"],
            verification_notes=row["verification_notes"],
        )

    def get_candidate(self, candidate_id: str) -> EventCandidate | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM event_candidates WHERE candidate_id=?", (candidate_id,)
            ).fetchone()
        return self._candidate(row) if row else None

    def list_candidates(self, status=None, limit=50, offset=0) -> list[EventCandidate]:
        clauses = []
        parameters = []
        if status:
            clauses.append("status=?")
            parameters.append(status)
        parameters.extend([limit, offset])
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM event_candidates" + (" WHERE " + " AND ".join(clauses) if clauses else "") +
                " ORDER BY semantic_score DESC,candidate_id LIMIT ? OFFSET ?",
                parameters,
            ).fetchall()
        return [self._candidate(row) for row in rows]

    def start_run(self, run: CandidateRun) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO candidate_runs (run_id,started_at,finished_at,status,record_json) VALUES (?,?,?,?,?)",
                (run.run_id, run.started_at.isoformat(), None, run.status, run.model_dump_json()),
            )

    def finish_run(self, run: CandidateRun) -> CandidateRun:
        with self._connection() as connection:
            connection.execute(
                "UPDATE candidate_runs SET finished_at=?,status=?,record_json=? WHERE run_id=?",
                (run.finished_at.isoformat() if run.finished_at else None,
                 run.status, run.model_dump_json(), run.run_id),
            )
        return run

    def list_runs(self, limit=20) -> list[CandidateRun]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM candidate_runs ORDER BY started_at DESC,run_id LIMIT ?", (limit,)
            ).fetchall()
        return [CandidateRun.model_validate_json(row["record_json"]) for row in rows]

    def review(self, candidate_id, action, event_title, event_type, reviewer, verification_notes):
        with self._lock, self._connection() as connection:
            row = connection.execute(
                "SELECT status,event_id,left_news_id,right_news_id FROM event_candidates WHERE candidate_id=?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise EventError("not_found", "候选不存在")
            if action == "reject":
                if row["status"] == "confirmed":
                    raise EventError("already_confirmed", "已确认候选不能直接拒绝，需人工处理事件档案")
                connection.execute(
                    "UPDATE event_candidates SET status='rejected',reviewed_at=?,reviewer=?,verification_notes=? "
                    "WHERE candidate_id=?",
                    (utc_now().isoformat(), reviewer, verification_notes, candidate_id),
                )
                return None
            if row["status"] == "rejected":
                raise EventError("already_rejected", "候选已拒绝，不能再次确认")
            if row["status"] == "confirmed":
                if not row["event_id"]:
                    raise EventError("event_read_failed", "候选已确认但缺少事件 ID")
                return row["event_id"]
            memberships = connection.execute(
                "SELECT event_id,news_id FROM finsight_event_members WHERE news_id IN (?,?)",
                (row["left_news_id"], row["right_news_id"]),
            ).fetchall()
            event_ids = {membership["event_id"] for membership in memberships}
            if len(event_ids) > 1:
                raise EventError("event_membership_conflict", "两篇新闻已属于不同事件")
            now = utc_now()
            if event_ids:
                event_id = event_ids.pop()
                event_row = connection.execute(
                    "SELECT record_json FROM finsight_events WHERE event_id=?", (event_id,)
                ).fetchone()
                if event_row is None:
                    raise EventError("event_read_failed", "关联事件不存在")
                event = EventRecord.model_validate_json(event_row["record_json"])
                new_ids = {row["left_news_id"], row["right_news_id"]}
                existing_ids = {membership["news_id"] for membership in memberships}
                changed = (
                    bool(new_ids - existing_ids)
                    or bool(event_title and event_title != event.event_title)
                    or verification_notes != event.verification_notes
                    or (event_type != "unknown" and event_type != event.event_type)
                )
                if changed:
                    connection.execute(
                        "INSERT INTO finsight_event_revisions (event_id,record_json,saved_at) VALUES (?,?,?)",
                        (event_id, event_row["record_json"], now.isoformat()),
                    )
                event = event.model_copy(update={
                    "event_title": event_title or event.event_title,
                    "event_type": event.event_type if event_type == "unknown" else event_type,
                    "last_seen_at": max(
                        [value for value in [event.last_seen_at, self.news.get(row["left_news_id"]).published_at,
                                           self.news.get(row["right_news_id"]).published_at] if value],
                        default=None,
                    ),
                    "updated_at": now if changed else event.updated_at,
                    "reviewer": reviewer,
                    "verification_notes": verification_notes,
                })
            else:
                if not event_title or len(event_title.strip()) < 3:
                    raise EventError("invalid_title", "首次确认事件需要至少 3 个字符的事件标题")
                event_id = "event:" + uuid4().hex[:24]
                published = [
                    value for value in [
                        self.news.get(row["left_news_id"]).published_at,
                        self.news.get(row["right_news_id"]).published_at,
                    ] if value
                ]
                event = EventRecord(
                    event_id=event_id,
                    event_title=event_title.strip(),
                    event_type=event_type,
                    summary=verification_notes,
                    first_seen_at=min(published, default=None),
                    last_seen_at=max(published, default=None),
                    created_at=now,
                    updated_at=now,
                    reviewer=reviewer,
                    verification_notes=verification_notes,
                )
                changed = True
            connection.execute(
                "INSERT INTO finsight_events "
                "(event_id,event_title,event_type,status,first_seen_at,last_seen_at,created_at,updated_at,record_json) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(event_id) DO UPDATE SET "
                "event_title=excluded.event_title,event_type=excluded.event_type,"
                "last_seen_at=excluded.last_seen_at,updated_at=excluded.updated_at,record_json=excluded.record_json",
                (
                    event.event_id, event.event_title, event.event_type, event.status,
                    event.first_seen_at.isoformat() if event.first_seen_at else None,
                    event.last_seen_at.isoformat() if event.last_seen_at else None,
                    event.created_at.isoformat(), event.updated_at.isoformat(), event.model_dump_json(),
                ),
            )
            for news_id in (row["left_news_id"], row["right_news_id"]):
                connection.execute(
                    "INSERT OR IGNORE INTO finsight_event_members (event_id,news_id,verification_notes,added_at) "
                    "VALUES (?,?,?,?)",
                    (event.event_id, news_id, verification_notes, now.isoformat()),
                )
            connection.execute(
                "UPDATE event_candidates SET status='confirmed',event_id=?,reviewed_at=?,reviewer=?,"
                "verification_notes=? WHERE candidate_id=?",
                (event.event_id, now.isoformat(), reviewer, verification_notes, candidate_id),
            )
            return event.event_id

    def get_event(self, event_id: str) -> EventDetail | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT record_json FROM finsight_events WHERE event_id=?", (event_id,)
            ).fetchone()
            if row is None:
                return None
            member_rows = connection.execute(
                "SELECT news_id,verification_notes FROM finsight_event_members WHERE event_id=? "
                "ORDER BY added_at,news_id",
                (event_id,),
            ).fetchall()
            revision_count = connection.execute(
                "SELECT COUNT(*) FROM finsight_event_revisions WHERE event_id=?", (event_id,)
            ).fetchone()[0]
        members = []
        for member in member_rows:
            record = self.news.get(member["news_id"])
            if record is None:
                raise EventError("material_not_found", "事件成员新闻不存在")
            members.append(EventTimelineItem(
                news_id=record.news_id,
                title=record.title,
                original_url=record.original_url,
                feed_id=record.feed_id,
                source_id=record.source_id,
                published_at=record.published_at,
                verification_notes=member["verification_notes"],
            ))
        members.sort(key=lambda item: (item.published_at is None, item.published_at, item.news_id))
        return EventDetail(
            event=EventRecord.model_validate_json(row["record_json"]),
            members=members,
            revision_count=revision_count,
            limitations=[
                "事件确认只表示关联经过复核，不表示各来源已独立验证全部事实。",
                "时间线使用原始发布时间；updated_at 是平台修改时间，不是事件最新发生时间。",
                "事件摘要来自复核说明，不是生成式新闻摘要。",
            ],
        )

    def list_events(self, limit=20) -> list[EventDetail]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT event_id FROM finsight_events ORDER BY updated_at DESC,event_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [self.get_event(row["event_id"]) for row in rows]

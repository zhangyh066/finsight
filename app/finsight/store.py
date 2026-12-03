from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from app.finsight.models import (
    AnalysisResult,
    AnalysisRun,
    AnalysisStats,
    CollectionRun,
    FinSightStats,
    NewsAnalysisResponse,
    NewsItem,
)
from app.finsight.rss import semantic_identity


SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    news_id TEXT PRIMARY KEY,
    canonical_url TEXT NOT NULL UNIQUE,
    source_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TEXT,
    published_at_precision TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    content_hash TEXT,
    content_scope TEXT NOT NULL,
    processing_status TEXT NOT NULL,
    duplicate_of TEXT,
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_news_source ON news(source_id);
CREATE INDEX IF NOT EXISTS idx_finsight_news_published ON news(published_at);
CREATE INDEX IF NOT EXISTS idx_finsight_news_hash ON news(content_hash);
CREATE TABLE IF NOT EXISTS news_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    content_hash TEXT,
    record_json TEXT NOT NULL,
    saved_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS collection_runs (
    run_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_runs_started ON collection_runs(started_at);
CREATE TABLE IF NOT EXISTS news_analysis (
    analysis_id TEXT PRIMARY KEY,
    news_id TEXT NOT NULL REFERENCES news(news_id) ON DELETE CASCADE,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    request_id TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    decision TEXT,
    result_json TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    UNIQUE(news_id, task, request_id)
);
CREATE INDEX IF NOT EXISTS idx_finsight_analysis_news ON news_analysis(news_id,input_hash,task);
CREATE TABLE IF NOT EXISTS analysis_runs (
    run_id TEXT PRIMARY KEY,
    feed_id TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    record_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_finsight_analysis_runs_started ON analysis_runs(started_at);
"""


class SQLiteFinSightStore:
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

    def upsert(self, record: NewsItem) -> str:
        with self._lock, self._connection() as connection:
            duplicate = None
            if record.content_hash:
                row = connection.execute(
                    "SELECT news_id FROM news WHERE content_hash=? AND news_id<>? "
                    "ORDER BY collected_at, news_id LIMIT 1",
                    (record.content_hash, record.news_id),
                ).fetchone()
                duplicate = row["news_id"] if row else None
            record = record.model_copy(update={"duplicate_of": duplicate})
            existing = connection.execute(
                "SELECT record_json FROM news WHERE canonical_url=?",
                (record.canonical_url,),
            ).fetchone()
            outcome = "inserted"
            if existing:
                previous = NewsItem.model_validate_json(existing["record_json"])
                if previous.news_id != record.news_id:
                    raise ValueError("规范化 URL 与既有 news_id 冲突")
                outcome = "unchanged" if semantic_identity(previous) == semantic_identity(record) else "updated"
                if outcome == "updated":
                    connection.execute(
                        "INSERT INTO news_revisions (news_id,content_hash,record_json,saved_at) VALUES (?,?,?,?)",
                        (previous.news_id, previous.content_hash, existing["record_json"], previous.collected_at.isoformat()),
                    )
            values = (
                record.news_id, record.canonical_url, record.source_id, record.feed_id,
                record.title, record.content,
                record.published_at.isoformat() if record.published_at else None,
                record.published_at_precision, record.collected_at.isoformat(), record.content_hash,
                record.content_scope, record.processing_status, record.duplicate_of,
                record.model_dump_json(),
            )
            connection.execute(
                "INSERT INTO news (news_id,canonical_url,source_id,feed_id,title,content,published_at,"
                "published_at_precision,collected_at,content_hash,content_scope,processing_status,"
                "duplicate_of,record_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(canonical_url) DO UPDATE SET source_id=excluded.source_id,"
                "feed_id=excluded.feed_id,title=excluded.title,content=excluded.content,published_at=excluded.published_at,"
                "published_at_precision=excluded.published_at_precision,collected_at=excluded.collected_at,"
                "content_hash=excluded.content_hash,content_scope=excluded.content_scope,"
                "processing_status=excluded.processing_status,duplicate_of=excluded.duplicate_of,"
                "record_json=excluded.record_json",
                values,
            )
            return outcome

    def get(self, news_id: str) -> NewsItem | None:
        with self._connection() as connection:
            row = connection.execute("SELECT record_json FROM news WHERE news_id=?", (news_id,)).fetchone()
        return NewsItem.model_validate_json(row["record_json"]) if row else None

    @staticmethod
    def _filters(q, source_id, published_after, published_before, processing_status):
        clauses = []
        parameters = []
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            clauses.append("(title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\')")
            parameters.extend([f"%{escaped}%", f"%{escaped}%"])
        if source_id:
            clauses.append("source_id=?")
            parameters.append(source_id)
        if published_after:
            clauses.append("published_at>=?")
            parameters.append(published_after.isoformat())
        if published_before:
            clauses.append("published_at<=?")
            parameters.append(published_before.isoformat())
        if processing_status:
            clauses.append("processing_status=?")
            parameters.append(processing_status)
        return (" WHERE " + " AND ".join(clauses) if clauses else ""), parameters

    def list(self, q=None, source_id=None, published_after=None, published_before=None,
             processing_status=None, limit=20, offset=0) -> list[NewsItem]:
        where, parameters = self._filters(q, source_id, published_after, published_before, processing_status)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM news" + where +
                " ORDER BY published_at IS NULL, published_at DESC, collected_at DESC, news_id LIMIT ? OFFSET ?",
                [*parameters, limit, offset],
            ).fetchall()
        return [NewsItem.model_validate_json(row["record_json"]) for row in rows]

    def count(self, q=None, source_id=None, published_after=None, published_before=None,
              processing_status=None) -> int:
        where, parameters = self._filters(q, source_id, published_after, published_before, processing_status)
        with self._connection() as connection:
            return connection.execute("SELECT COUNT(*) FROM news" + where, parameters).fetchone()[0]

    def start_run(self, run: CollectionRun) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO collection_runs (run_id,source_id,feed_id,started_at,finished_at,status,record_json) "
                "VALUES (?,?,?,?,?,?,?)",
                (run.run_id, run.source_id, run.feed_id, run.started_at.isoformat(), None,
                 run.status, run.model_dump_json()),
            )

    def finish_run(self, run: CollectionRun) -> CollectionRun:
        with self._connection() as connection:
            connection.execute(
                "UPDATE collection_runs SET finished_at=?,status=?,record_json=? WHERE run_id=?",
                (run.finished_at.isoformat() if run.finished_at else None,
                 run.status, run.model_dump_json(), run.run_id),
            )
        return run

    def list_runs(self, limit=20) -> list[CollectionRun]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM collection_runs ORDER BY started_at DESC,run_id LIMIT ?", (limit,)
            ).fetchall()
        return [CollectionRun.model_validate_json(row["record_json"]) for row in rows]

    def stats(self) -> FinSightStats:
        with self._connection() as connection:
            total = connection.execute("SELECT COUNT(*) FROM news").fetchone()[0]
            content = connection.execute("SELECT COUNT(*) FROM news WHERE content_hash IS NOT NULL").fetchone()[0]
            published = connection.execute("SELECT COUNT(*) FROM news WHERE published_at IS NOT NULL").fetchone()[0]
            duplicates = connection.execute("SELECT COUNT(*) FROM news WHERE duplicate_of IS NOT NULL").fetchone()[0]
            sources = dict(connection.execute(
                "SELECT source_id,COUNT(*) FROM news GROUP BY source_id ORDER BY source_id"
            ).fetchall())
            latest_published = connection.execute("SELECT MAX(published_at) FROM news").fetchone()[0]
            latest_collected = connection.execute("SELECT MAX(collected_at) FROM news").fetchone()[0]
        return FinSightStats(
            news_total=total,
            with_content_count=content,
            with_published_at_count=published,
            duplicate_count=duplicates,
            by_source=sources,
            latest_published_at=datetime.fromisoformat(latest_published) if latest_published else None,
            latest_collected_at=datetime.fromisoformat(latest_collected) if latest_collected else None,
            limitations=[
                "统计只覆盖已配置来源的已采集 feed，不代表全网新闻或市场热度。",
                "内容字段为 feed 必要内容或摘要，内容存在率不等于全文覆盖率。",
                "duplicate_of 只表示正文哈希一致，不自动证明首发机构或来源独立性。",
            ],
        )

    def save_analysis(self, result: AnalysisResult) -> None:
        with self._lock, self._connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO news_analysis "
                "(analysis_id,news_id,task,status,request_id,input_hash,decision,result_json,retrieved_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    result.analysis_id, result.news_id, result.task, result.status,
                    result.request_id, result.input_hash, result.decision,
                    result.model_dump_json(), result.retrieved_at.isoformat(),
                ),
            )

    def completed_tasks(self, news_id: str, input_hash: str) -> set[str]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT DISTINCT task FROM news_analysis "
                "WHERE news_id=? AND input_hash=? AND status='completed'",
                (news_id, input_hash),
            ).fetchall()
        return {row["task"] for row in rows}

    def current_analysis(self, task: str | None = None) -> list[AnalysisResult]:
        clauses = ["a.input_hash=n.content_hash", "a.status='completed'"]
        parameters = []
        if task:
            clauses.append("a.task=?")
            parameters.append(task)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT a.result_json FROM news_analysis a JOIN news n ON n.news_id=a.news_id WHERE " +
                " AND ".join(clauses),
                parameters,
            ).fetchall()
        latest = {}
        for row in rows:
            result = AnalysisResult.model_validate_json(row["result_json"])
            key = (result.news_id, result.task)
            if key not in latest or result.retrieved_at > latest[key].retrieved_at:
                latest[key] = result
        return list(latest.values())

    def list_pending(self, feed_id: str | None, limit: int) -> list[NewsItem]:
        clauses = ["content_hash IS NOT NULL"]
        parameters = []
        for task in ("emotion", "newscat", "entity"):
            clauses.append(
                "NOT EXISTS (SELECT 1 FROM news_analysis a WHERE a.news_id=news.news_id "
                "AND a.input_hash=news.content_hash AND a.status='completed' AND a.task=?)"
            )
            parameters.append(task)
        if feed_id:
            clauses.append("feed_id=?")
            parameters.append(feed_id)
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM news WHERE " + " AND ".join(clauses) +
                " ORDER BY published_at IS NULL,published_at DESC,collected_at DESC,news_id LIMIT ?",
                parameters,
            ).fetchall()
        return [NewsItem.model_validate_json(row["record_json"]) for row in rows]

    def analysis_for_news(self, news_id: str) -> NewsAnalysisResponse | None:
        record = self.get(news_id)
        if record is None:
            return None
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT result_json FROM news_analysis WHERE news_id=? "
                "ORDER BY retrieved_at,analysis_id",
                (news_id,),
            ).fetchall()
        history = [AnalysisResult.model_validate_json(row["result_json"]) for row in rows]
        current = [result for result in history if result.input_hash == record.content_hash]
        latest = {}
        for result in current:
            latest[result.task] = result
        return NewsAnalysisResponse(
            news_id=news_id,
            current_input_hash=record.content_hash,
            items=sorted(latest.values(), key=lambda result: result.task),
            history_count=max(0, len(history) - len(latest)),
            limitations=[
                "模型结果只描述输入文本，不构成股票预测、经营事实或投资建议。",
                "只有 input_hash 与当前正文匹配的结果才属于当前版本；历史请求单独保留。",
                "没有人工真值时，模型输出分布不能解释为准确率或 Macro-F1。",
            ],
        )

    def start_analysis_run(self, run: AnalysisRun) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO analysis_runs (run_id,feed_id,started_at,finished_at,status,record_json) "
                "VALUES (?,?,?,?,?,?)",
                (run.run_id, run.feed_id, run.started_at.isoformat(), None,
                 run.status, run.model_dump_json()),
            )

    def finish_analysis_run(self, run: AnalysisRun) -> AnalysisRun:
        with self._connection() as connection:
            connection.execute(
                "UPDATE analysis_runs SET finished_at=?,status=?,record_json=? WHERE run_id=?",
                (run.finished_at.isoformat() if run.finished_at else None,
                 run.status, run.model_dump_json(), run.run_id),
            )
        return run

    def list_analysis_runs(self, limit=20) -> list[AnalysisRun]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT record_json FROM analysis_runs ORDER BY started_at DESC,run_id LIMIT ?",
                (limit,),
            ).fetchall()
        return [AnalysisRun.model_validate_json(row["record_json"]) for row in rows]

    def analysis_stats(self) -> AnalysisStats:
        with self._connection() as connection:
            news_total = connection.execute("SELECT COUNT(*) FROM news").fetchone()[0]
            feed_by_news = dict(connection.execute("SELECT news_id,feed_id FROM news").fetchall())
            rows = connection.execute(
                "SELECT a.result_json FROM news_analysis a JOIN news n ON n.news_id=a.news_id "
                "AND n.content_hash=a.input_hash WHERE a.status='completed'"
            ).fetchall()
            error_attempts = connection.execute(
                "SELECT COUNT(*) FROM news_analysis WHERE status='error'"
            ).fetchone()[0]
        latest = {}
        for row in rows:
            result = AnalysisResult.model_validate_json(row["result_json"])
            key = (result.news_id, result.task)
            if key not in latest or result.retrieved_at > latest[key].retrieved_at:
                latest[key] = result
        tasks_by_news = {}
        decisions = {}
        answers = {}
        truncated = 0
        for (news_id, task), result in latest.items():
            tasks_by_news.setdefault(news_id, set()).add(task)
            if result.decision:
                decisions.setdefault(task, {})
                decisions[task][result.decision] = decisions[task].get(result.decision, 0) + 1
            if result.answer is not None:
                answers.setdefault(task, {})
                answers[task][result.answer] = answers[task].get(result.answer, 0) + 1
            truncated += int("input_truncated" in result.flags)
        fully = sum(len(tasks) == 3 for tasks in tasks_by_news.values())
        partial = sum(0 < len(tasks) < 3 for tasks in tasks_by_news.values())
        fully_by_feed = {}
        for news_id, tasks in tasks_by_news.items():
            if len(tasks) == 3:
                feed_id = feed_by_news[news_id]
                fully_by_feed[feed_id] = fully_by_feed.get(feed_id, 0) + 1
        return AnalysisStats(
            news_total=news_total,
            fully_analyzed_news_count=fully,
            partially_analyzed_news_count=partial,
            unanalyzed_news_count=news_total - fully - partial,
            fully_analyzed_by_feed=fully_by_feed,
            task_success_count=len(latest),
            task_error_attempt_count=error_attempts,
            decision_counts=decisions,
            answer_counts=answers,
            input_truncated_count=truncated,
            limitations=[
                "模型结果只描述 feed 输入文本，不构成经营事实、股票预测或投资建议。",
                "输出分布和 decision 不是准确率；当前没有人工真值，不计算 Macro-F1。",
                "错误数是历史失败请求次数；成功数只统计当前正文版本的每新闻每任务最新结果。",
            ],
        )

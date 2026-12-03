import json
import sqlite3
from collections import Counter
from statistics import median

from app.config import settings
from app.finsight.models import AnalysisResult, AnalysisRun, NewsItem


def percentile95(values):
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(len(ordered) * 0.95 + 0.999999) - 1))
    return ordered[index]


def main():
    uri = f"file:{settings.finsight_db_path.as_posix()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA query_only=ON")
    news = {
        row[0]: NewsItem.model_validate_json(row[1])
        for row in connection.execute("SELECT news_id,record_json FROM news").fetchall()
    }
    history = [
        AnalysisResult.model_validate_json(row[0])
        for row in connection.execute("SELECT result_json FROM news_analysis").fetchall()
    ]
    runs = [
        AnalysisRun.model_validate_json(row[0])
        for row in connection.execute("SELECT record_json FROM analysis_runs").fetchall()
    ]
    orphan_count = connection.execute(
        "SELECT COUNT(*) FROM news_analysis a LEFT JOIN news n ON n.news_id=a.news_id "
        "WHERE n.news_id IS NULL"
    ).fetchone()[0]
    mismatch_count = connection.execute(
        "SELECT COUNT(*) FROM news_analysis a JOIN news n ON n.news_id=a.news_id "
        "WHERE a.input_hash<>n.content_hash"
    ).fetchone()[0]
    connection.close()
    latest = {}
    for result in history:
        if result.news_id not in news or result.input_hash != news[result.news_id].content_hash:
            continue
        key = (result.news_id, result.task)
        if key not in latest or result.retrieved_at > latest[key].retrieved_at:
            latest[key] = result
    current = list(latest.values())
    tasks_by_news = Counter(result.news_id for result in current if result.status == "completed")
    complete_news = {news_id for news_id, count in tasks_by_news.items() if count == 3}
    by_feed = Counter()
    for news_id in complete_news:
        by_feed[news[news_id].feed_id] += 1
    decisions = {}
    for result in current:
        if result.decision:
            decisions.setdefault(result.task, {})
            key = f"{result.decision}"
            decisions[result.task][key] = decisions[result.task].get(key, 0) + 1
    versions = {}
    for result in current:
        versions.setdefault(result.task, set()).add((result.adapter_version, result.prompt_version))
    latencies = [result.wall_ms for result in current if result.wall_ms is not None]
    latest_runs = {}
    for run in sorted(runs, key=lambda item: item.started_at, reverse=True):
        if run.feed_id:
            latest_runs.setdefault(run.feed_id, run)
    report = {
        "read_mode": "sqlite mode=ro immutable=1",
        "news_total": len(news),
        "fully_analyzed_news_count": len(complete_news),
        "unanalyzed_news_count": len(news) - len(complete_news),
        "fully_analyzed_by_feed": dict(by_feed),
        "current_completed_task_count": sum(result.status == "completed" for result in current),
        "unique_analysis_id_count": len({result.analysis_id for result in history}),
        "unique_model_request_id_count": len({
            result.request_id for result in history if not result.request_id.startswith("local:")
        }),
        "task_counts": dict(Counter(result.task for result in current)),
        "decision_counts": decisions,
        "input_truncated_count": sum("input_truncated" in result.flags for result in current),
        "error_attempt_count": sum(result.status == "error" for result in history),
        "orphan_analysis_count": orphan_count,
        "current_content_hash_mismatch_count": mismatch_count,
        "wall_ms": {
            "minimum": min(latencies, default=None),
            "median": median(latencies) if latencies else None,
            "p95": percentile95(latencies),
            "maximum": max(latencies, default=None),
        },
        "model_versions": {
            task: [
                {"adapter_version": adapter, "prompt_version": prompt}
                for adapter, prompt in sorted(values, key=lambda item: (str(item[0]), str(item[1])))
            ]
            for task, values in versions.items()
        },
        "latest_runs": [run.model_dump(mode="json") for run in latest_runs.values()],
        "evaluation_status": "unlabeled",
        "macro_f1": None,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

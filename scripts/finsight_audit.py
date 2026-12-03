import json
import sqlite3
from collections import Counter
from statistics import median

from app.config import settings
from app.finsight.models import CollectionRun, NewsItem
from app.finsight.sources import SOURCE_BY_FEED


def main():
    uri = f"file:{settings.finsight_db_path.as_posix()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA query_only=ON")
    rows = connection.execute("SELECT record_json FROM news").fetchall()
    records = [NewsItem.model_validate_json(row[0]) for row in rows]
    runs = [
        CollectionRun.model_validate_json(row[0])
        for row in connection.execute("SELECT record_json FROM collection_runs").fetchall()
    ]
    connection.close()
    lengths = [len(record.content) for record in records]
    published = [record.published_at for record in records if record.published_at]
    latest_runs = {}
    for run in sorted(runs, key=lambda item: item.started_at, reverse=True):
        if run.feed_id in SOURCE_BY_FEED:
            latest_runs.setdefault(run.feed_id, run)
    report = {
        "database": str(settings.finsight_db_path),
        "read_mode": "sqlite mode=ro immutable=1",
        "news_total": len(records),
        "unique_canonical_url_count": len({record.canonical_url for record in records}),
        "unique_news_id_count": len({record.news_id for record in records}),
        "by_feed": dict(Counter(record.feed_id for record in records)),
        "by_processing_status": dict(Counter(record.processing_status for record in records)),
        "missing_title_count": sum(not record.title for record in records),
        "missing_content_count": sum(not record.content for record in records),
        "missing_published_at_count": sum(record.published_at is None for record in records),
        "source_item_id_present_count": sum(bool(record.source_item_id) for record in records),
        "https_url_count": sum(record.canonical_url.startswith("https://") for record in records),
        "unique_title_count": len({record.title for record in records}),
        "unique_content_hash_count": len({record.content_hash for record in records}),
        "duplicate_of_count": sum(bool(record.duplicate_of) for record in records),
        "truncated_excerpt_count": sum(
            any("截取前" in limitation for limitation in record.limitations)
            for record in records
        ),
        "content_characters": {
            "minimum": min(lengths, default=0),
            "median": median(lengths) if lengths else 0,
            "maximum": max(lengths, default=0),
        },
        "earliest_published_at": min(published).isoformat() if published else None,
        "latest_published_at": max(published).isoformat() if published else None,
        "inactive_feed_run_count": sum(run.feed_id not in SOURCE_BY_FEED for run in runs),
        "latest_runs": [run.model_dump(mode="json") for run in latest_runs.values()],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

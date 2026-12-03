import argparse
import json

from app.config import settings
from app.finsight.fetcher import HttpxFeedFetcher
from app.finsight.ingestion import FinSightIngestionService
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


def main():
    parser = argparse.ArgumentParser(description="采集已配置的 FinSight 公开 RSS feed")
    parser.add_argument("--feed", action="append", choices=[source.feed_id for source in SOURCES])
    args = parser.parse_args()
    store = SQLiteFinSightStore(settings.finsight_db_path)
    service = FinSightIngestionService(store, HttpxFeedFetcher(settings.finsight_http_timeout_seconds))
    feed_ids = args.feed or [source.feed_id for source in SOURCES if source.enabled]
    runs = [service.collect(feed_id).model_dump(mode="json") for feed_id in feed_ids]
    print(json.dumps({
        "runs": runs,
        "stats": store.stats().model_dump(mode="json"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

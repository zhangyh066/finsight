import argparse
import json

from app.adapters.fincuge_client import FinCUGEAdapter
from app.config import settings
from app.finsight.analysis import FinSightAnalysisService, run_all_pending
from app.finsight.sources import SOURCES
from app.finsight.store import SQLiteFinSightStore


def main():
    parser = argparse.ArgumentParser(description="使用现有 FinCUGE 单实例串行分析 FinSight 新闻")
    parser.add_argument("--feed", choices=[source.feed_id for source in SOURCES])
    parser.add_argument("--limit", type=int, default=10, choices=range(1, 21))
    parser.add_argument("--news-id")
    parser.add_argument("--all-pending", action="store_true")
    parser.add_argument("--chunk-size", type=int, default=20, choices=range(1, 21))
    parser.add_argument("--max-batches", type=int, default=50, choices=range(1, 101))
    args = parser.parse_args()
    if args.all_pending and args.news_id:
        parser.error("--all-pending 不能与 --news-id 同时使用")
    store = SQLiteFinSightStore(settings.finsight_db_path)
    analyzer = FinCUGEAdapter(settings.fincuge_base_url, settings.fincuge_timeout_seconds)
    service = FinSightAnalysisService(store, analyzer)
    if args.all_pending:
        runs, stopped_early = run_all_pending(
            service,
            feed_id=args.feed,
            chunk_size=args.chunk_size,
            max_batches=args.max_batches,
        )
        print(json.dumps({
            "runs": [{
                "run_id": run.run_id,
                "feed_id": run.feed_id,
                "status": run.status,
                "requested_count": run.requested_count,
                "processed_count": run.processed_count,
                "completed_news_count": run.completed_news_count,
                "pending_news_count": run.pending_news_count,
                "task_success_count": run.task_success_count,
                "task_error_count": run.task_error_count,
                "skipped_existing_count": run.skipped_existing_count,
                "errors": run.errors,
            } for run in runs],
            "stopped_early": stopped_early,
            "analysis_stats": store.analysis_stats().model_dump(mode="json"),
        }, ensure_ascii=False, indent=2))
        return
    run = service.run(feed_id=args.feed, limit=args.limit, news_id=args.news_id)
    print(json.dumps({
        "run": run.model_dump(mode="json"),
        "analysis_stats": store.analysis_stats().model_dump(mode="json"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

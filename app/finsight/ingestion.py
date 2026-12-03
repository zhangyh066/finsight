from uuid import uuid4

from app.finsight.fetcher import FeedFetchError
from app.finsight.models import CollectionRun
from app.finsight.rss import FeedParseError, parse_feed
from app.finsight.sources import get_source
from app.schemas import utc_now


class FinSightIngestionService:
    def __init__(self, store, fetcher):
        self.store = store
        self.fetcher = fetcher

    def collect(self, feed_id: str) -> CollectionRun:
        source = get_source(feed_id)
        if source is None:
            raise KeyError(feed_id)
        run = CollectionRun(
            run_id=uuid4().hex,
            source_id=source.source_id,
            feed_id=source.feed_id,
            started_at=utc_now(),
            status="running",
            limitations=[source.provenance_notes],
        )
        self.store.start_run(run)
        try:
            fetched = self.fetcher.fetch(source)
            run = run.model_copy(update={
                "http_status": fetched.http_status,
                "content_bytes": len(fetched.content),
            })
            records, errors, fetched_count = parse_feed(fetched.content, source, utc_now())
        except (FeedFetchError, FeedParseError) as exc:
            return self.store.finish_run(run.model_copy(update={
                "finished_at": utc_now(),
                "status": "error",
                "error_count": 1,
                "errors": [str(exc)],
            }))
        outcomes = {"inserted": 0, "updated": 0, "unchanged": 0}
        for record in records:
            try:
                outcome = self.store.upsert(record)
                outcomes[outcome] += 1
            except Exception as exc:
                errors.append(f"{record.canonical_url}：保存失败 {type(exc).__name__}")
        accepted = sum(outcomes.values())
        limitations = [*run.limitations]
        if fetched_count > source.max_items:
            limitations.append(f"本次按配置只处理前 {source.max_items} 条，feed 实际返回 {fetched_count} 条。")
        if any(record.processing_status == "partial" for record in records):
            limitations.append("部分记录缺少正文或发布时间，已保留并标记 partial。")
        if fetched_count == 0:
            errors.append("feed 没有新闻条目")
        status = "available"
        if accepted == 0:
            status = "error"
        elif errors or fetched_count > accepted:
            status = "partial"
        return self.store.finish_run(run.model_copy(update={
            "finished_at": utc_now(),
            "status": status,
            "fetched_count": fetched_count,
            "accepted_count": accepted,
            "inserted_count": outcomes["inserted"],
            "updated_count": outcomes["updated"],
            "unchanged_count": outcomes["unchanged"],
            "skipped_count": max(0, fetched_count - accepted),
            "error_count": len(errors),
            "errors": errors,
            "limitations": limitations,
        }))

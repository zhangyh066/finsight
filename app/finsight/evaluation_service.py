from app.finsight.evaluation import (
    GUIDELINES_VERSION,
    REVIEWED_STATUSES,
    build_annotation_record,
    build_evaluation_report,
)
from app.finsight.evaluation_store import EvaluationRepository
from app.finsight.models import (
    EvaluationQueueResponse,
    EvaluationRecord,
    EvaluationReport,
    EvaluationReviewRequest,
    EvaluationReviewResponse,
)
from app.schemas import utc_now


class EvaluationError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class FinSightEvaluationService:
    def __init__(self, news_store, repository: EvaluationRepository):
        self.news = news_store
        self.repository = repository

    @staticmethod
    def _limitations():
        return [
            "人工标签与模型输出分开保存；模型预测不会自动成为人工真值。",
            "仅评价当前 feed 摘要，不利用外部事实补写标签，也不外推到市场总体。",
            "reviewer 是人工责任标识，API 不提供账号认证，正式评审仍需人员管理。",
        ]

    def _records(self, feed_id=None):
        news_items = self.news.list(limit=100000)
        if feed_id:
            news_items = [record for record in news_items if record.feed_id == feed_id]
        current = self.repository.current_map()
        analysis_by_news = {}
        for result in self.news.current_analysis():
            analysis_by_news.setdefault(result.news_id, []).append(result)
        records = []
        reviewed_count = 0
        needs_review_count = 0
        stale_review_count = 0
        incomplete_count = 0
        for news in news_items:
            results = analysis_by_news.get(news.news_id, [])
            if len(results) != 3 or not news.content_hash:
                incomplete_count += 1
                continue
            base = build_annotation_record(news, results)
            reviewed = current.get(news.news_id)
            if reviewed is not None:
                base["history_count"] = reviewed.history_count
                if reviewed.content_hash == news.content_hash:
                    base["human_labels"] = reviewed.human_labels.model_dump()
                    base["review"] = reviewed.review.model_dump()
                    if reviewed.review.status in REVIEWED_STATUSES:
                        reviewed_count += 1
                    elif reviewed.review.status == "needs_review":
                        needs_review_count += 1
                else:
                    base["review"] = reviewed.review.model_copy(update={"status": "stale"}).model_dump()
                    stale_review_count += 1
            records.append(EvaluationRecord.model_validate(base))
        coverage = {
            "total_news": len(news_items),
            "reviewed_record_count": reviewed_count,
            "needs_review_count": needs_review_count,
            "stale_review_count": stale_review_count,
            "incomplete_count": incomplete_count,
        }
        return records, coverage

    def queue(self, feed_id=None, limit=20, offset=0) -> EvaluationQueueResponse:
        records, coverage = self._records(feed_id)
        items = records[offset:offset + limit]
        return EvaluationQueueResponse(
            status="available" if items else "missing",
            items=items,
            total=len(records),
            limit=limit,
            offset=offset,
            reviewed_count=coverage["reviewed_record_count"],
            needs_review_count=coverage["needs_review_count"],
            stale_review_count=coverage["stale_review_count"],
            incomplete_count=coverage["incomplete_count"],
            limitations=self._limitations(),
        )

    def review(self, request: EvaluationReviewRequest) -> EvaluationReviewResponse:
        news = self.news.get(request.news_id)
        if news is None:
            raise KeyError(request.news_id)
        if news.content_hash != request.content_hash:
            raise EvaluationError("stale_content", "新闻正文已变化，请基于最新内容重新评审")
        current = self.repository.current_map().get(news.news_id)
        if (
            current is not None and current.content_hash == request.content_hash
            and current.review.status == "adjudicated" and request.status != "adjudicated"
        ):
            raise EvaluationError("already_adjudicated", "已终审记录只能由新的终审修订覆盖")
        analysis = self.news.analysis_for_news(news.news_id)
        if analysis is None or len(analysis.items) != 3 or any(
            result.status != "completed" for result in analysis.items
        ):
            raise EvaluationError("analysis_incomplete", "三项当前正文模型分析完成后才能提交人工评审")
        record = build_annotation_record(news, analysis.items)
        record["human_labels"] = request.human_labels.model_dump()
        record["review"] = {
            "status": request.status,
            "reviewer": request.reviewer,
            "reviewed_at": utc_now().isoformat(),
            "guidelines_version": request.guidelines_version or GUIDELINES_VERSION,
            "notes": request.review_notes,
        }
        saved = self.repository.save(EvaluationRecord.model_validate(record))
        return EvaluationReviewResponse(
            status=saved.review.status,
            record=saved,
            history_count=saved.history_count,
            limitations=self._limitations(),
        )

    def history(self, news_id: str) -> list[EvaluationRecord]:
        if self.news.get(news_id) is None:
            raise KeyError(news_id)
        return self.repository.history(news_id)

    def metrics(self) -> EvaluationReport:
        records, coverage = self._records()
        report = build_evaluation_report([record.model_dump(mode="json") for record in records])
        task_counts = {
            task: report[task].get("evaluated_count", 0)
            for task in ("emotion", "newscat", "entity")
        }
        if not any(task_counts.values()):
            status = "unlabeled"
        elif coverage["incomplete_count"] or any(
            count < len(records) for count in task_counts.values()
        ):
            status = "partial"
        else:
            status = "available"
        coverage.update({
            "eligible_record_count": len(records),
            "evaluated_by_task": task_counts,
        })
        return EvaluationReport(
            record_count=report["record_count"],
            emotion=report["emotion"],
            newscat=report["newscat"],
            entity=report["entity"],
            by_feed=report["by_feed"],
            by_content_length=report["by_content_length"],
            review_coverage=coverage,
            evaluation_status=status,
            limitations=[*report["limitations"], *self._limitations()],
        )

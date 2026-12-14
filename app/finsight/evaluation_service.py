import hashlib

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
    EvaluationSampleRequest,
    EvaluationSampleResponse,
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

    @staticmethod
    def _blind_record(record: EvaluationRecord) -> EvaluationRecord:
        payload = record.model_dump(mode="json")
        payload["model_outputs"] = {}
        payload["human_labels"] = {
            "emotion": {"label": None, "notes": None},
            "newscat": {"label": None, "product_category": None, "notes": None},
            "entity": {"text": None, "entity_type": None, "notes": None},
        }
        payload["review"] = {
            "status": "unlabeled",
            "reviewer": None,
            "reviewed_at": None,
            "guidelines_version": "finsight-eval-v1",
            "notes": None,
        }
        payload["history_count"] = 0
        return EvaluationRecord.model_validate(payload)

    def _sample_with_review_state(self, sample: EvaluationSampleResponse) -> EvaluationSampleResponse:
        current = self.repository.current_map()
        items = []
        reviewed_count = 0
        for item in sample.items:
            reviewed = current.get(item.news_id)
            if reviewed is None:
                items.append(item)
                continue
            if reviewed.content_hash != item.content_hash:
                items.append(item.model_copy(update={
                    "review": item.review.model_copy(update={"status": "stale"})
                }))
                continue
            status = reviewed.review.status
            reviewed_count += int(status in REVIEWED_STATUSES)
            items.append(item.model_copy(update={
                "model_outputs": reviewed.model_outputs if status in REVIEWED_STATUSES else {},
                "human_labels": reviewed.human_labels,
                "review": reviewed.review,
                "history_count": reviewed.history_count,
            }))
        status = "completed" if items and reviewed_count == len(items) else sample.status
        return sample.model_copy(update={
            "items": items,
            "reviewed_count": reviewed_count,
            "status": status,
        })

    def create_sample(self, request: EvaluationSampleRequest) -> EvaluationSampleResponse:
        records, _ = self._records()
        candidates = [record for record in records if record.review.status == "unlabeled"]
        groups = {}
        for record in candidates:
            length_group = (
                "short" if len(record.text) < 200
                else "medium" if len(record.text) < 800
                else "long"
            )
            groups.setdefault((record.feed_id, length_group), []).append(record)
        for group in groups.values():
            group.sort(key=lambda record: hashlib.sha256(
                f"{request.seed}|{record.news_id}".encode("utf-8")
            ).hexdigest())
        selected = []
        for index in range(request.target_count):
            for key in sorted(groups):
                if groups[key] and len(selected) < request.target_count:
                    selected.append(groups[key].pop(0))
        identity = "stratified_blind_v1|" + request.seed + "|" + "|".join(
            record.news_id for record in selected
        )
        sample_id = "eval:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        existing = self.repository.get_sample(sample_id)
        if existing is not None:
            return self._sample_with_review_state(existing)
        limitations = [
            "固定分层样本按来源与文本长度轮换，不表示总体新闻分布，不用于外推市场指标。",
            "人工提交前隐藏模型答案；提交后才显示对照。Agent 不代替人员填写人工真值。",
        ]
        if len(selected) < request.target_count:
            limitations.append(
                f"当前只有 {len(selected)} 条未评审且分析完整的材料，少于目标 {request.target_count} 条；指标必须标为小样本。"
            )
        sample = self.repository.save_sample(EvaluationSampleResponse(
            sample_id=sample_id,
            created_at=utc_now(),
            status="partial" if len(selected) < request.target_count else "available",
            target_count=request.target_count,
            reviewed_count=0,
            items=[self._blind_record(record) for record in selected],
            limitations=limitations,
        ))
        return self._sample_with_review_state(sample)

    def get_sample(self, sample_id: str) -> EvaluationSampleResponse | None:
        sample = self.repository.get_sample(sample_id)
        return self._sample_with_review_state(sample) if sample is not None else None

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

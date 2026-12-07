from __future__ import annotations

import re
from datetime import datetime
from functools import lru_cache
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.finsight.models import TopicAssignment, TopicBuildRun, TopicDetail, TopicTrendPoint
from app.finsight.topic_definitions import TOPIC_BY_ID, TOPIC_DEFINITIONS, TOPIC_VERSION
from app.schemas import utc_now


class TopicError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@lru_cache(maxsize=256)
def _alias_pattern(alias):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(alias) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def extract_topics(record) -> list[TopicAssignment]:
    if not record.content_hash or record.content_scope == "metadata_only":
        return []
    assignments = []
    for definition in TOPIC_DEFINITIONS:
        matches = []
        for alias in definition.aliases:
            for field, text in (("title", record.title), ("content", record.content)):
                match = _alias_pattern(alias).search(text)
                if match:
                    matches.append((0 if field == "title" else 1, -len(alias), match.start(), alias, field, text, match))
        if not matches:
            continue
        matches.sort(key=lambda item: item[:3])
        _, _, _, alias, field, text, match = matches[0]
        assignments.append(TopicAssignment(
            news_id=record.news_id,
            topic_id=definition.topic_id,
            input_hash=record.content_hash,
            match_version=definition.match_version,
            matched_alias=text[match.start():match.end()],
            match_field=field,
            start_offset=match.start(),
            end_offset=match.end(),
            evidence_text=text[max(0, match.start() - 30):min(len(text), match.end() + 30)],
        ))
    return assignments


class FinSightTopicService:
    def __init__(self, repository, events):
        self.repository = repository
        self.events = events

    def build(self, records) -> TopicBuildRun:
        if hasattr(self.repository, "session"):
            with self.repository.session():
                return self._build(records)
        return self._build(records)

    def _build(self, records) -> TopicBuildRun:
        run = TopicBuildRun(
            run_id=uuid4().hex,
            started_at=utc_now(),
            status="running",
            match_version=TOPIC_VERSION,
            limitations=[
                "主题来自版本化字面别名，不是 FinCUGE 主题模型或事件聚类。",
                "主题新闻数量只描述当前采集样本，不表示市场热度或投资者关注度。",
            ],
        )
        self.repository.start_run(run)
        new = existing = 0
        errors = []
        grouped = []
        for record in records:
            try:
                grouped.append((record, extract_topics(record)))
            except Exception as exc:
                errors.append(f"{record.news_id}: {type(exc).__name__}")
        if hasattr(self.repository, "save_assignments"):
            assignments = [assignment for _, items in grouped for assignment in items]
            try:
                new, existing = self.repository.save_assignments(assignments)
            except Exception:
                new = existing = 0
                for record, items in grouped:
                    try:
                        for assignment in items:
                            if self.repository.save_assignment(assignment):
                                new += 1
                            else:
                                existing += 1
                    except Exception as exc:
                        errors.append(f"{record.news_id}: {type(exc).__name__}")
        else:
            for record, items in grouped:
                try:
                    for assignment in items:
                        if self.repository.save_assignment(assignment):
                            new += 1
                        else:
                            existing += 1
                except Exception as exc:
                    errors.append(f"{record.news_id}: {type(exc).__name__}")
        return self.repository.finish_run(run.model_copy(update={
            "finished_at": utc_now(),
            "status": "partial" if errors else "available",
            "processed_news_count": len(records),
            "assignment_count": new + existing,
            "new_assignment_count": new,
            "existing_assignment_count": existing,
            "errors": errors,
        }))

    def list(self, query=None):
        topics = []
        normalized = query.casefold() if query else None
        for definition in TOPIC_DEFINITIONS:
            if normalized and normalized not in definition.canonical_name.casefold() and not any(
                normalized in alias.casefold() for alias in definition.aliases
            ):
                continue
            topics.append(self.repository.summary(
                definition,
                event_count=len(self.repository.event_ids_for_topic(definition.topic_id)),
            ))
        return topics

    def trend(self, topic_id, start_at=None, end_at=None) -> list[TopicTrendPoint]:
        counts = {}
        for news_id, published in self.repository.publication_rows(topic_id):
            if not published:
                continue
            published_at = datetime.fromisoformat(published)
            if start_at and published_at < start_at:
                continue
            if end_at and published_at > end_at:
                continue
            date = published_at.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat()
            counts.setdefault(date, set()).add(news_id)
        return [
            TopicTrendPoint(date=date, news_count=len(news_ids))
            for date, news_ids in sorted(counts.items())
        ]

    def detail(self, topic_id) -> TopicDetail:
        definition = TOPIC_BY_ID.get(topic_id)
        if definition is None:
            raise TopicError("not_found", "主题不存在")
        event_ids = self.repository.event_ids_for_topic(topic_id)
        events = [self.events.repository.get_event(event_id).event for event_id in event_ids]
        return TopicDetail(
            topic=self.repository.summary(definition, event_count=len(event_ids)),
            news=self.repository.news_for_topic(topic_id),
            related_events=events,
            trend=self.trend(topic_id),
            limitations=[
                "主题关联不等于事件关联，相关事件仅来自已经复核的事件成员。",
                "趋势按原始发布时间转换为 Asia/Shanghai 日期，未使用采集时间替代。",
                "别名命中是字面规则结果，不代表全文语义或投资重要性。",
            ],
        )

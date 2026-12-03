import hashlib
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

from app.finsight.agent_tools import article_evidence, event_evidence
from app.finsight.models import (
    Briefing,
    BriefingCoverage,
    BriefingItem,
    BriefingSection,
)
from app.schemas import utc_now


TEMPLATE_VERSION = "briefing-template-v1"


class FinSightBriefingService:
    def __init__(self, repository, events, topics):
        self.repository = repository
        self.events = events
        self.topics = topics

    @staticmethod
    def _local_date(value: datetime | None) -> str | None:
        return value.astimezone(ZoneInfo("Asia/Shanghai")).date().isoformat() if value else None

    def generate(self, date: str, top_k: int = 5) -> Briefing:
        all_records = self.repository.news.list(limit=100000)
        records = [record for record in all_records if self._local_date(record.published_at) == date]
        events = [
            detail for detail in self.events.repository.list_events(100)
            if self._local_date(detail.event.last_seen_at) == date
        ]
        candidates = [
            candidate for candidate in self.events.repository.list_candidates(status="needs_review", limit=100)
            if any(self._local_date(value) == date for value in [candidate.left_published_at, candidate.right_published_at] if value)
        ][:top_k]
        evidence = []
        sections = []

        event_items = []
        for detail in events:
            archive = event_evidence(detail)
            evidence.append(archive)
            member_ids = []
            for member in detail.members:
                record = self.repository.news.get(member.news_id)
                item = article_evidence(record)
                evidence.append(item)
                member_ids.append(item.evidence_id)
            event_items.append(BriefingItem(
                text=f"《{detail.event.event_title}》：{len(detail.members)} 篇材料，复核人 {detail.event.reviewer}。",
                evidence_ids=[archive.evidence_id, *member_ids],
                status="available",
            ))
        sections.append(BriefingSection(
            section_id="events",
            title="已复核事件",
            status="available" if event_items else "missing",
            items=event_items or [BriefingItem(
                text="当前日期没有已复核事件，不以主题或候选替代事件档案。",
                evidence_ids=[],
                status="missing",
            )],
        ))

        feed_counts = dict(Counter(record.feed_id for record in records))
        overview_ids = []
        for record in records:
            item = article_evidence(record)
            evidence.append(item)
            overview_ids.append(item.evidence_id)
        overview_text = (
            f"本日已采集 {len(records)} 条材料，按 feed 分布为 {feed_counts}；"
            f"已复核事件 {len(events)} 个。数量只描述当前样本，不表示市场热度。"
        )
        sections.append(BriefingSection(
            section_id="domain_overview",
            title="本日信息概况",
            status="available" if records or events else "missing",
            items=[BriefingItem(
                text=overview_text if records else "本日没有已采集新闻，无法生成领域概况。",
                evidence_ids=overview_ids,
                status="available" if records else "missing",
            )],
        ))

        for section_id, title, topic_ids in (
            ("policy_updates", "政策相关原文", ["monetary_policy", "fiscal_policy"]),
            ("industry_news", "产业与科技动态", ["artificial_intelligence", "semiconductor", "industry_economy"]),
        ):
            selected = {}
            for topic_id in topic_ids:
                for topic_news in self.topics.repository.news_for_topic(topic_id):
                    if self._local_date(topic_news.published_at) == date:
                        selected[topic_news.news_id] = topic_news
            ordered = sorted(
                selected.values(),
                key=lambda item: (item.published_at is None, item.published_at, item.news_id),
                reverse=True,
            )[:top_k]
            items = []
            for topic_news in ordered:
                record = self.repository.news.get(topic_news.news_id)
                item = article_evidence(record)
                evidence.append(item)
                items.append(BriefingItem(
                    text=f"《{record.title}》（{record.publisher}，{record.published_at.isoformat() if record.published_at else '时间未知'}）",
                    evidence_ids=[item.evidence_id],
                    status="available",
                ))
            sections.append(BriefingSection(
                section_id=section_id,
                title=title,
                status="available" if items else "missing",
                items=items or [BriefingItem(
                    text="当前日期没有该主题的直接原文命中，不生成相关政策或产业事件。",
                    evidence_ids=[],
                    status="missing",
                )],
            ))

        watch_items = []
        for candidate in candidates:
            left = self.repository.news.get(candidate.left_news_id)
            right = self.repository.news.get(candidate.right_news_id)
            left_evidence = article_evidence(left)
            right_evidence = article_evidence(right)
            evidence.extend([left_evidence, right_evidence])
            watch_items.append(BriefingItem(
                text=(
                    f"待核查：《{candidate.left_title}》与《{candidate.right_title}》；"
                    f"原因：{'、'.join(candidate.conflict_reasons) or '关联尚待确认'}。"
                ),
                evidence_ids=[left_evidence.evidence_id, right_evidence.evidence_id],
                status="needs_review",
            ))
        sections.append(BriefingSection(
            section_id="watch_items",
            title="待核查事项",
            status="needs_review" if watch_items else "missing",
            items=watch_items or [BriefingItem(
                text="当前没有待核查候选。该状态只适用于本次筛选，不代表全部事实已确认。",
                evidence_ids=[],
                status="missing",
            )],
        ))

        evidence = list({item.evidence_id: item for item in evidence}.values())
        evidence_ids = {item.evidence_id for item in evidence}
        for section in sections:
            for item in section.items:
                if any(evidence_id not in evidence_ids for evidence_id in item.evidence_ids):
                    raise RuntimeError("简报包含不存在的 evidence_id")
        identity = "|".join([
            TEMPLATE_VERSION,
            date,
            str(top_k),
            *sorted(record.news_id for record in records),
            *sorted(detail.event.event_id for detail in events),
        ])
        published = [record.published_at for record in records if record.published_at]
        status = (
            "missing" if not records and not events
            else "partial" if any(record.content_scope == "excerpt" for record in records) or candidates
            else "available"
        )
        briefing = Briefing(
            briefing_id="briefing:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
            briefing_date=date,
            generated_at=utc_now(),
            status=status,
            sections=sections,
            evidence=evidence,
            coverage=BriefingCoverage(
                news_count=len(records),
                feed_counts=feed_counts,
                with_content_count=sum(bool(record.content) for record in records),
                excerpt_count=sum(record.content_scope == "excerpt" for record in records),
                confirmed_event_count=len(events),
                needs_review_candidate_count=len(candidates),
                earliest_published_at=min(published, default=None),
                latest_published_at=max(published, default=None),
            ),
            limitations=[
                "简报为确定性模板，不是外部 LLM 摘要或投资评级。",
                "只覆盖指定日期的已采集材料，不代表全网全部重要财经事件。",
                "feed 均为摘要或片段时，简报状态为 partial，不表示全文覆盖。",
                "主题、候选和新闻数量不表示市场热度、投资者情绪或经济景气程度。",
            ],
        )
        return self.repository.save(briefing)

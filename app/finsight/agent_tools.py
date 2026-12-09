from app.finsight.events import FinSightEventService, TOPIC_TERMS
from app.finsight.models import AgentEvidence
from app.services.deduplication import numeric_signature, title_similarity


class AgentError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def article_evidence(record) -> AgentEvidence:
    return AgentEvidence(
        evidence_id=f"{record.news_id}:article",
        kind="news_article",
        title=record.title,
        source=record.publisher,
        source_locator=record.canonical_url,
        url=record.original_url,
        published_at=record.published_at,
        text=f"{record.title}\n{record.content}",
        limitations=[*record.limitations, "这是来源材料，不是模型验证后的企业事实。"],
    )


def event_evidence(detail) -> AgentEvidence:
    return AgentEvidence(
        evidence_id=f"{detail.event.event_id}:archive",
        kind="event_archive",
        title=detail.event.event_title,
        source="FinSightEvents",
        source_locator=f"SQLite finsight_events/{detail.event.event_id}",
        text="\n".join([
            detail.event.model_dump_json(),
            *[member.title for member in detail.members],
        ]),
        published_at=detail.event.last_seen_at,
        limitations=[
            "事件关联经过复核，但不表示事实已独立验证。",
            "事件摘要来自复核说明，不是生成式摘要。",
        ],
    )


class AgentTools:
    EVENT_TERMS = TOPIC_TERMS | {"国家统计局", "利润", "收入", "增长", "下降", "政策"}

    def __init__(self, news_store, retrieval, events):
        self.news = news_store
        self.retrieval = retrieval
        self.events = events

    def search_news(self, query, start_at=None, end_at=None, top_k=5):
        if not query:
            records = self.news.list(
                published_after=start_at,
                published_before=end_at,
                limit=top_k,
            )
            return {
                "records": records,
                "lexical_hit_count": None,
                "max_semantic_score": None,
                "browse": True,
                "manifest_hash": None,
                "snapshot_current": None,
                "snapshot_created_at": None,
            }
        response = self.retrieval.search(
            self.news.list(limit=100000),
            query=query,
            top_k=top_k,
            published_after=start_at,
            published_before=end_at,
        )
        records = []
        for hit in response.hits:
            record = hit.snapshot_record
            if record is None and response.snapshot_current:
                record = self.news.get(hit.news_id)
            if record is None:
                raise AgentError(
                    "snapshot_record_missing",
                    "历史索引快照未内嵌原始证据，不能用当前正文替代；请重建一次索引后再使用快照回退。",
                )
            records.append(record)
        return {
            "records": records,
            "lexical_hit_count": response.lexical_hit_count,
            "max_semantic_score": max((hit.semantic_score for hit in response.hits), default=None),
            "browse": False,
            "manifest_hash": response.manifest_hash,
            "snapshot_current": response.snapshot_current,
            "snapshot_created_at": response.snapshot_created_at,
        }

    def search_events(self, query="", limit=5):
        query_text = query.casefold()
        terms = {
            term.strip().casefold() for term in self.EVENT_TERMS
            if term.strip() and term.strip().casefold() in query_text
        }
        matches = []
        for detail in self.events.repository.list_events(100):
            text = "\n".join([
                detail.event.event_title,
                detail.event.event_type,
                *[member.title for member in detail.members],
            ]).casefold()
            if not query or terms.intersection(text.split()) or any(term in text for term in terms):
                matches.append((len([term for term in terms if term in text]), detail))
            elif not terms and query_text in text:
                matches.append((1, detail))
        matches.sort(key=lambda item: (-item[0], item[1].event.updated_at, item[1].event.event_id))
        return [detail for _, detail in matches[:limit]]

    def get_event_detail(self, event_id):
        detail = self.events.repository.get_event(event_id)
        if detail is None:
            raise AgentError("not_found", "事件不存在")
        return {
            "detail": detail,
            "records": [self.get_news_detail(member.news_id) for member in detail.members],
        }

    def get_news_detail(self, news_id):
        record = self.news.get(news_id)
        if record is None:
            raise AgentError("not_found", "新闻不存在")
        return record

    def compare_news(self, left_id, right_id):
        left = self.get_news_detail(left_id)
        right = self.get_news_detail(right_id)
        shared = set(FinSightEventService._shared_terms(left, right))
        left_numbers = numeric_signature(left.content)
        right_numbers = numeric_signature(right.content)
        return {
            "left": left,
            "right": right,
            "metrics": {
                "shared_terms": sorted(shared),
                "left_only_numbers": sorted(left_numbers - right_numbers),
                "right_only_numbers": sorted(right_numbers - left_numbers),
                "same_publisher": left.publisher == right.publisher,
                "same_feed": left.feed_id == right.feed_id,
                "time_distance_days": (
                    abs((left.published_at - right.published_at).total_seconds()) / 86400
                    if left.published_at and right.published_at else None
                ),
                "title_similarity": title_similarity(left.title, right.title),
            },
        }

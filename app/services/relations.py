import hashlib
from datetime import datetime
from itertools import combinations

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.schemas import (
    ContentRights,
    EventCandidate,
    EventCluster,
    EventStatus,
    NewsRecord,
    SourceGroupAssignment,
    SourceType,
)
from app.services.deduplication import assess_event_candidate, event_conflict_reasons


class MaterialRelationService:
    def __init__(self, store: SQLiteNewsStore):
        self.store = store

    def assign_source_group(self, news_id: str, assignment: SourceGroupAssignment) -> NewsRecord:
        record = self._get(news_id)
        for other in self.store.list():
            group = other.article.source_group_id
            if other.article.news_id == news_id or group != assignment.source_group_id:
                continue
            if (
                other.article.origin_publisher
                and other.article.origin_publisher != assignment.origin_publisher
            ):
                raise AdapterError("SourceGroup", "origin_conflict", "同一来源组的首发机构不一致")
            if (
                other.article.syndication_of
                and assignment.syndication_of
                and other.article.syndication_of != assignment.syndication_of
            ):
                raise AdapterError("SourceGroup", "syndication_conflict", "同一来源组的首发材料不一致")
        article = record.article.model_copy(update={
            "source_group_id": assignment.source_group_id,
            "origin_publisher": assignment.origin_publisher,
            "source_independence": assignment.source_independence,
            "syndication_of": assignment.syndication_of,
            "verification_notes": assignment.verification_notes,
        })
        self.store.save(record.model_copy(update={"article": article}))
        return self._get(news_id)

    def correct_classification(
        self,
        news_id: str,
        source_type: SourceType,
        document_type: str,
        verification_notes: str,
    ) -> NewsRecord:
        if len(verification_notes.strip()) < 10:
            raise AdapterError("Classification", "invalid_verification_notes", "分类修正必须保留核查说明")
        record = self._get(news_id)
        article = record.article.model_copy(update={
            "source_type": source_type,
            "document_type": document_type,
            "verification_notes": verification_notes,
        })
        self.store.save(record.model_copy(update={"article": article}))
        return self._get(news_id)

    def detect_candidates(self, stock_code: str) -> list[EventCandidate]:
        records = self._allowed_text_records(f"cn_share:{stock_code}")
        candidates = []
        for left, right in combinations(records, 2):
            candidate = assess_event_candidate(left.article, right.article)
            if candidate:
                candidates.append(candidate)
        return candidates

    def create_candidate_event(self, news_ids: list[str], verification_notes: str) -> EventCluster:
        records = self._records(news_ids)
        self._ensure_no_confirmed_membership(records)
        reasons = self._conflicts(records)
        status = EventStatus.needs_review if reasons else EventStatus.candidate
        event_id = self._event_id(records)
        self.store.assign_event(event_id, status, records, verification_notes)
        return self._get_event(event_id)

    def confirm_event(self, news_ids: list[str], verification_notes: str) -> EventCluster:
        records = self._records(news_ids)
        event_id = self._event_id(records)
        if any(record.article.event_id and record.article.event_id != event_id for record in records):
            raise AdapterError("EventService", "event_membership_conflict", "材料已属于其他已确认事件")
        conflicts = self._conflicts(records)
        if conflicts:
            raise AdapterError(
                "EventService",
                "event_conflict",
                "存在冲突，不能确认事件：" + "；".join(conflicts),
            )
        self.store.assign_event(event_id, EventStatus.confirmed, records, verification_notes)
        return self._get_event(event_id)

    def list_events(self, stock_code: str | None = None) -> list[EventCluster]:
        company_id = f"cn_share:{stock_code}" if stock_code else None
        return [self._map_event(row) for row in self.store.list_event_rows(company_id)]

    def _records(self, news_ids: list[str]) -> list[NewsRecord]:
        unique_ids = list(dict.fromkeys(news_ids))
        records = [self._get(news_id) for news_id in unique_ids]
        company_ids = {record.article.company_id for record in records}
        if len(company_ids) != 1:
            raise AdapterError("EventService", "event_company_conflict", "事件材料必须属于同一企业")
        return records

    def _get(self, news_id: str) -> NewsRecord:
        record = self.store.get(news_id)
        if record is None:
            raise AdapterError("EventService", "material_not_found", f"材料不存在：{news_id}")
        return record

    def _allowed_text_records(self, company_id: str) -> list[NewsRecord]:
        return [
            record for record in self.store.list(company_id)
            if record.article.content_rights in {ContentRights.full_text, ContentRights.excerpt_only}
        ]

    @staticmethod
    def _ensure_no_confirmed_membership(records: list[NewsRecord]) -> None:
        if any(record.article.event_id for record in records):
            raise AdapterError("EventService", "event_membership_conflict", "材料已属于已确认事件")

    def _conflicts(self, records: list[NewsRecord]) -> list[str]:
        conflicts = []
        for left, right in combinations(records, 2):
            if left.article.content_rights not in {ContentRights.full_text, ContentRights.excerpt_only}:
                continue
            if right.article.content_rights not in {ContentRights.full_text, ContentRights.excerpt_only}:
                continue
            reasons = event_conflict_reasons(left.article, right.article)
            conflicts.extend(
                f"{left.article.news_id}/{right.article.news_id}: {reason}" for reason in reasons
            )
        return list(dict.fromkeys(conflicts))

    @staticmethod
    def _event_id(records: list[NewsRecord]) -> str:
        company_id = records[0].article.company_id
        member_ids = sorted(record.article.news_id for record in records)
        identity = company_id + "|" + "|".join(member_ids)
        return "event:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]

    def _get_event(self, event_id: str) -> EventCluster:
        for event in self.list_events():
            if event.event_id == event_id:
                return event
        raise AdapterError("EventService", "event_read_failed", "事件保存后无法读取")

    @staticmethod
    def _map_event(row: dict) -> EventCluster:
        return EventCluster(
            event_id=row["event_id"],
            company_id=row["company_id"],
            status=row["status"],
            material_ids=row["material_ids"],
            first_published_at=datetime.fromisoformat(row["first_published_at"]),
            last_updated_at=datetime.fromisoformat(row["last_updated_at"]),
            verification_notes=row["verification_notes"],
        )

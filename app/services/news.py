import hashlib
from typing import Protocol
from uuid import uuid4

from app.adapters.errors import AdapterError
from app.adapters.fincuge_client import FinCUGEAdapter
from app.schemas import (
    ContentRights,
    ContentScope,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsInput,
    NewsRecord,
    utc_now,
)
from app.services.company_resolver import CompanyResolver


class NewsRepository(Protocol):
    def save(self, record: NewsRecord) -> None: ...

    def get(self, news_id: str) -> NewsRecord | None: ...

    def list(self, company_id: str | None = None) -> list[NewsRecord]: ...


class NewsService:
    def __init__(
        self,
        companies: CompanyResolver,
        fincuge: FinCUGEAdapter,
        store: NewsRepository,
    ):
        self.companies = companies
        self.fincuge = fincuge
        self.store = store

    def analyze(self, news_input: NewsInput) -> NewsRecord:
        if news_input.content_rights in {ContentRights.unknown, ContentRights.metadata_only}:
            raise AdapterError(
                "NewsInput",
                "content_rights_required",
                "内容使用权限未确认或仅允许元数据，禁止正文分析和保存",
            )
        company = self.companies.get(news_input.stock_code).profile
        original_url = news_input.original_url or news_input.url
        identity = "|".join([
            company.company_id,
            str(original_url),
            news_input.title,
            news_input.text,
        ])
        news_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        collected_at = utc_now()
        article = NewsArticle(
            news_id=news_id,
            company_id=company.company_id,
            stock_code=company.stock_code,
            company_name=company.company_name,
            title=news_input.title,
            text=news_input.text,
            source=news_input.source,
            source_name=news_input.source_name or news_input.source,
            source_type=news_input.source_type,
            publisher=news_input.publisher or news_input.source,
            source_locator=str(original_url),
            retrieved_at=collected_at,
            collected_at=collected_at,
            published_at=news_input.published_at,
            published_at_precision=news_input.published_at_precision,
            url=news_input.url,
            original_url=original_url,
            event_type=news_input.event_type,
            access_basis=news_input.access_basis,
            content_rights=news_input.content_rights,
            source_independence=news_input.source_independence,
            verification_status=news_input.verification_status,
            verification_notes=news_input.verification_notes,
            source_group_id=news_input.source_group_id,
            event_id=news_input.event_id,
            origin_publisher=news_input.origin_publisher,
            syndication_of=news_input.syndication_of,
            content_scope=(
                ContentScope.excerpt
                if news_input.content_rights == ContentRights.excerpt_only
                else news_input.content_scope
            ),
            collection_method=news_input.collection_method,
            document_type=news_input.document_type,
            document_id=news_input.document_id,
            case_number=news_input.case_number,
            reporting_period=news_input.reporting_period,
        )
        outputs = self.fincuge.analyze(article.text, event_type=article.event_type)
        analysis = NewsAnalysis(
            analysis_id=uuid4().hex,
            news_id=news_id,
            company_id=company.company_id,
            emotion=self._map_result("emotion", outputs["emotion"]),
            news_category=self._map_result("newscat", outputs["newscat"]),
            entity=self._map_result("entity", outputs["entity"]),
            source_locator="FinCUGE /api/emotion + /api/newscat + /api/entity",
        )
        record = NewsRecord(article=article, analysis=analysis, saved_at=collected_at)
        self.store.save(record)
        return self.get(news_id)

    def get(self, news_id: str) -> NewsRecord:
        record = self.store.get(news_id)
        if record is None:
            raise AdapterError("NewsStore", "not_found", f"新闻记录不存在：{news_id}")
        return self._apply_content_rights(record)

    def list(self, stock_code: str | None = None) -> list[NewsRecord]:
        company_id = f"cn_share:{stock_code}" if stock_code else None
        return [self._apply_content_rights(record) for record in self.store.list(company_id)]

    @staticmethod
    def _apply_content_rights(record: NewsRecord) -> NewsRecord:
        if record.article.content_rights not in {ContentRights.unknown, ContentRights.metadata_only}:
            return record
        article = record.article.model_copy(update={
            "text": "内容使用权限未确认，正文仅保留用于审计，禁止展示或新的模型分析。",
            "content_scope": ContentScope.metadata_only,
        })
        return record.model_copy(update={"article": article})

    @staticmethod
    def _map_result(task: str, raw: dict) -> FinCUGEResult:
        return FinCUGEResult(
            task=task,
            answer=raw["answer"],
            raw=raw.get("raw"),
            confidence=raw.get("confidence"),
            decision=raw["decision"],
            decision_reason=raw["decision_reason"],
            schema_valid=raw.get("schema_valid"),
            request_id=raw["request_id"],
            adapter_version=raw.get("adapter_version"),
            prompt_version=raw.get("prompt_version"),
            flags=raw.get("flags", []),
            probs=raw.get("probs"),
            wall_ms=raw.get("wall_ms"),
            raw_response=raw,
        )

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

from app.finsight.models import CollectionRun, NewsItem, SourceConfig
from app.finsight.rss import canonicalize_url, clean_text, parse_published_at
from app.finsight.stock_news import StockNewsFetchResult
from app.schemas import utc_now
from app.services.deduplication import content_fingerprint


@dataclass(frozen=True)
class AkShareFeedDefinition:
    source: SourceConfig
    method: str
    title_field: str
    content_field: str
    published_field: str
    url_field: str
    supported: bool = True
    unsupported_reason: str | None = None


def _definition(
    feed_id: str,
    name: str,
    publisher: str,
    feed_url: str,
    host: str,
    method: str,
    title_field: str = "标题",
    content_field: str = "内容",
    published_field: str = "发布时间",
    url_field: str = "链接",
    max_items: int = 100,
    supported: bool = True,
    unsupported_reason: str | None = None,
) -> AkShareFeedDefinition:
    source_id = feed_id
    return AkShareFeedDefinition(
        source=SourceConfig(
            source_id=source_id,
            feed_id=feed_id,
            name=name,
            publisher=publisher,
            source_type="aggregated_news",
            feed_url=feed_url,
            allowed_item_hosts=frozenset({host}),
            max_items=max_items,
            enabled=supported,
            provenance_notes=(
                "AKShare 多频道实验适配器；只保存上游摘要或必要片段和逐篇链接，"
                "不推断全文授权、首发机构或来源独立性。"
            ),
        ),
        method=method,
        title_field=title_field,
        content_field=content_field,
        published_field=published_field,
        url_field=url_field,
        supported=supported,
        unsupported_reason=unsupported_reason,
    )


AKSHARE_FEEDS = (
    _definition(
        "akshare_global_em", "东方财富·全球财经快讯", "东方财富",
        "https://kuaixun.eastmoney.com/7_24.html", "finance.eastmoney.com",
        "stock_news_global_em", content_field="摘要", max_items=200,
    ),
    _definition(
        "akshare_global_cls", "财联社·电报", "财联社",
        "https://www.cls.cn/telegraph", "www.cls.cn",
        "stock_news_global_cls", content_field="内容", published_field="发布日期",
        url_field="", supported=False,
        unsupported_reason="当前返回契约没有逐篇原文链接，未接入正式新闻库。",
    ),
    _definition(
        "akshare_global_sina", "新浪财经·全球财经快讯", "新浪财经",
        "https://finance.sina.com.cn/7x24", "finance.sina.com.cn",
        "stock_news_global_sina", title_field="", content_field="内容", published_field="时间",
        url_field="", supported=False,
        unsupported_reason="当前返回契约缺少逐篇标题和原文链接，未接入正式新闻库。",
    ),
    _definition(
        "akshare_global_futu", "富途牛牛·快讯", "富途牛牛",
        "https://news.futunn.com/main/live", "news.futunn.com",
        "stock_news_global_futu", max_items=50,
    ),
    _definition(
        "akshare_global_ths", "同花顺财经·全球财经直播", "同花顺财经",
        "https://news.10jqka.com.cn/realtimenews.html", "news.10jqka.com.cn",
        "stock_news_global_ths", max_items=20,
    ),
)
FEED_BY_ID = {definition.source.feed_id: definition for definition in AKSHARE_FEEDS}


class AkShareFeedError(RuntimeError):
    pass


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    try:
        if value != value:
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def parse_akshare_feed_item(
    row: Mapping[str, Any],
    definition: AkShareFeedDefinition,
    collected_at: datetime,
) -> NewsItem:
    if not definition.supported:
        raise AkShareFeedError(definition.unsupported_reason or "来源未启用")
    source = definition.source
    title = clean_text(_text(row.get(definition.title_field)))
    content = clean_text(_text(row.get(definition.content_field)))
    raw_url = _text(row.get(definition.url_field))
    if not title:
        raise ValueError("标题为空")
    if not raw_url:
        raise ValueError("逐篇原文链接为空，未使用频道页代替")
    canonical_url = canonicalize_url(raw_url, source)
    truncated = len(content) > source.excerpt_chars
    content = content[:source.excerpt_chars].rstrip()
    published_at, precision = parse_published_at(
        _text(row.get(definition.published_field)), source.default_timezone
    )
    limitations = [source.provenance_notes]
    if truncated:
        limitations.append(f"内容按权限边界截取前 {source.excerpt_chars} 字符。")
    if published_at is None:
        limitations.append("原始发布时间缺失或无法解析，未使用采集时间替代。")
    if not content:
        limitations.append("上游未提供可用摘要，仅保存元数据与链接，不执行模型正文分析。")
    return NewsItem(
        news_id="news:" + hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:24],
        source_id=source.source_id,
        feed_id=source.feed_id,
        source_name=source.name,
        publisher=source.publisher,
        source_type=source.source_type,
        title=title,
        content=content,
        content_scope="excerpt" if content else "metadata_only",
        original_url=canonical_url,
        canonical_url=canonical_url,
        published_at=published_at,
        published_at_precision=precision,
        collected_at=collected_at,
        content_hash=content_fingerprint(content) if content else None,
        processing_status="collected" if content and published_at else "partial",
        parser_version=f"akshare-feed-v1:{definition.method}",
        limitations=limitations,
    )


def source_view(definition: AkShareFeedDefinition) -> dict:
    return {
        "feed_id": definition.source.feed_id,
        "name": definition.source.name,
        "publisher": definition.source.publisher,
        "method": definition.method,
        "supported": definition.supported,
        "enabled": definition.source.enabled,
        "max_items": definition.source.max_items,
        "content_rights": definition.source.content_rights,
        "limitations": [
            definition.unsupported_reason or definition.source.provenance_notes,
            "真实可用性以采集批次为准，配置存在不代表上游持续在线。",
        ],
    }


class AkShareFeedClient:
    def __init__(self, timeout_seconds: float = 60, max_attempts: int = 2, retry_delay_seconds: float = 0.5):
        self.timeout_seconds = timeout_seconds
        if max_attempts < 1 or retry_delay_seconds < 0:
            raise ValueError("重试次数至少为 1，重试延迟不能为负数")
        self.max_attempts = max_attempts
        self.retry_delay_seconds = retry_delay_seconds

    def fetch(self, feed_id: str, limit: int) -> StockNewsFetchResult:
        definition = FEED_BY_ID.get(feed_id)
        if definition is None:
            raise AkShareFeedError("未配置的 AKShare 频道")
        if not definition.supported:
            raise AkShareFeedError(definition.unsupported_reason or "来源未启用")
        root = Path(__file__).resolve().parent.parent.parent
        environment = os.environ.copy()
        environment.update({
            "PYTHONPATH": str(root),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        })
        last_error = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                completed = subprocess.run(
                    [sys.executable, "-m", "app.finsight.akshare_worker"],
                    input=json.dumps({"feed_id": feed_id, "limit": limit}, ensure_ascii=False),
                    cwd=root,
                    env=environment,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout_seconds,
                    check=False,
                )
                if completed.returncode != 0:
                    detail = (completed.stderr or completed.stdout)[-500:].strip()
                    raise AkShareFeedError(f"AKShare 子进程失败：{detail}")
                try:
                    payload = json.loads(completed.stdout)
                    records = [NewsItem.model_validate(item) for item in payload["records"]]
                    return StockNewsFetchResult(
                        records=records,
                        errors=list(payload["errors"]),
                        fetched_count=payload["fetched_count"],
                        not_collected_count=payload["not_collected_count"],
                    )
                except (ValueError, KeyError, TypeError) as exc:
                    raise AkShareFeedError("AKShare 子进程返回契约无效") from exc
            except (subprocess.TimeoutExpired, AkShareFeedError) as exc:
                last_error = exc
                if attempt < self.max_attempts:
                    time.sleep(self.retry_delay_seconds)
        if isinstance(last_error, subprocess.TimeoutExpired):
            raise AkShareFeedError(f"AKShare 频道超过 {self.timeout_seconds} 秒超时") from last_error
        raise last_error


class AkShareFeedService:
    def __init__(self, store, client=None, companies=None):
        self.store = store
        self.client = client or AkShareFeedClient()
        self.companies = companies

    def collect(self, feed_id: str, limit: int = 100, company=None) -> CollectionRun:
        definition = FEED_BY_ID.get(feed_id)
        if definition is None:
            raise KeyError(feed_id)
        source = definition.source
        if not 1 <= limit <= source.max_items:
            raise ValueError(f"单次采集数量必须在 1–{source.max_items} 之间")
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
            if not definition.supported:
                raise AkShareFeedError(definition.unsupported_reason or "来源未启用")
            fetched = self.client.fetch(feed_id, limit)
        except AkShareFeedError as exc:
            return self.store.finish_run(run.model_copy(update={
                "finished_at": utc_now(),
                "status": "error",
                "error_count": 1,
                "errors": [str(exc)],
            }))
        outcomes = {"inserted": 0, "updated": 0, "unchanged": 0}
        errors = list(fetched.errors)
        for record in fetched.records:
            try:
                outcomes[self.store.upsert(record)] += 1
                if company is not None and self.companies is not None:
                    self.companies.associate(company, record)
            except Exception as exc:
                errors.append(f"{record.canonical_url}：保存或企业关联失败 {type(exc).__name__}")
        accepted = sum(outcomes.values())
        limitations = list(run.limitations)
        if fetched.fetched_count == 0:
            limitations.append("上游本次返回 0 条材料，未生成替代新闻。")
        if fetched.not_collected_count:
            limitations.append(
                f"按用户请求上限，另有 {fetched.not_collected_count} 条有效记录未采集；不属于失败。"
            )
        if errors and accepted == 0:
            status = "error"
        elif errors:
            status = "partial"
        else:
            status = "available"
        return self.store.finish_run(run.model_copy(update={
            "finished_at": utc_now(),
            "status": status,
            "fetched_count": fetched.fetched_count,
            "accepted_count": accepted,
            "inserted_count": outcomes["inserted"],
            "updated_count": outcomes["updated"],
            "unchanged_count": outcomes["unchanged"],
            "skipped_count": max(0, fetched.fetched_count - accepted),
            "error_count": len(errors),
            "errors": errors,
            "limitations": limitations,
        }))

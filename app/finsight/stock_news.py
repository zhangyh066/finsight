from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping
from uuid import uuid4

from app.finsight.models import CollectionRun, NewsItem, SourceConfig
from app.finsight.rss import canonicalize_url, clean_text, parse_published_at
from app.schemas import utc_now
from app.services.deduplication import content_fingerprint


PARSER_VERSION = "akshare-stock-news-v1"
STOCK_NEWS_SOURCE = SourceConfig(
    source_id="eastmoney_stock_news",
    feed_id="eastmoney_stock_news",
    name="东方财富·个股新闻（AKShare）",
    publisher="东方财富聚合",
    source_type="aggregated_news",
    feed_url="https://so.eastmoney.com/news/s?keyword=300750",
    allowed_item_hosts=frozenset({
        "finance.eastmoney.com",
        "stock.eastmoney.com",
        "emcreative.eastmoney.com",
        "caifuhao.eastmoney.com",
    }),
    provenance_notes=(
        "AKShare stock_news_em 是东方财富上游数据的开源封装，不是官方开放授权新闻 API；"
        "只保存返回的必要摘要片段、真实文章来源和链接，不推断全文转载权或来源独立性。"
    ),
)


class StockNewsFetchError(RuntimeError):
    pass


class StockNewsParseError(ValueError):
    pass


@dataclass(frozen=True)
class StockNewsFetchResult:
    records: list[NewsItem]
    errors: list[str]
    fetched_count: int
    not_collected_count: int = 0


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


def parse_stock_news_item(
    row: Mapping[str, Any],
    stock_code: str,
    collected_at: datetime,
    excerpt_chars: int = 4000,
) -> NewsItem:
    title = clean_text(_text(row.get("新闻标题")))
    publisher = clean_text(_text(row.get("文章来源")))
    raw_url = _text(row.get("新闻链接"))
    if not title:
        raise StockNewsParseError("新闻标题为空")
    if not publisher:
        raise StockNewsParseError("文章来源缺失，未使用聚合平台冒充原始发布者")
    if not raw_url:
        raise StockNewsParseError("新闻链接为空")
    canonical_url = canonicalize_url(raw_url, STOCK_NEWS_SOURCE)
    content = clean_text(_text(row.get("新闻内容")))
    truncated = len(content) > excerpt_chars
    content = content[:excerpt_chars].rstrip()
    published_at, precision = parse_published_at(
        _text(row.get("发布时间")), STOCK_NEWS_SOURCE.default_timezone
    )
    limitations = [
        "内容来自 AKShare 返回的东方财富个股新闻摘要或必要片段，不表示完整正文或全文转载授权。",
        "文章来源按上游字段保留；聚合收录、内容重复和相似报道均不证明来源独立或事实已核实。",
    ]
    if truncated:
        limitations.append(f"内容按权限边界截取前 {excerpt_chars} 字符。")
    if published_at is None:
        limitations.append("来源发布时间缺失或无法解析，未使用采集时间替代。")
    if not content:
        limitations.append("上游未提供可用摘要，仅保存元数据与链接，不执行模型正文分析。")
    return NewsItem(
        news_id="news:" + hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:24],
        source_id=STOCK_NEWS_SOURCE.source_id,
        feed_id=STOCK_NEWS_SOURCE.feed_id,
        source_name=STOCK_NEWS_SOURCE.name,
        publisher=publisher,
        source_type=STOCK_NEWS_SOURCE.source_type,
        title=title,
        content=content,
        content_scope="excerpt" if content else "metadata_only",
        original_url=canonical_url,
        canonical_url=canonical_url,
        source_item_id=stock_code,
        published_at=published_at,
        published_at_precision=precision,
        collected_at=collected_at,
        content_hash=content_fingerprint(content) if content else None,
        processing_status="collected" if content and published_at else "partial",
        parser_version=PARSER_VERSION,
        limitations=limitations,
    )


class AkShareStockNewsClient:
    def __init__(self, search_get=None):
        self.search_get = search_get

    def _rows(self, stock_code: str, limit: int) -> list[dict]:
        if self.search_get is None:
            try:
                from akshare.utils import http
            except ImportError as exc:
                raise StockNewsFetchError("缺少 AKShare 依赖，请安装项目 requirements.txt") from exc
            self.search_get = http.curl_get
        parameters = {
            "uid": "",
            "keyword": stock_code,
            "type": ["cmsArticleWebOld"],
            "client": "web",
            "clientType": "web",
            "clientVersion": "curr",
            "param": {"cmsArticleWebOld": {
                "searchScope": "default",
                "sort": "time",
                "pageIndex": 1,
                "pageSize": limit,
                "preTag": "<em>",
                "postTag": "</em>",
            }},
        }
        try:
            response = self.search_get(
                "https://search-api-web.eastmoney.com/search/jsonp",
                params={"cb": "finsight", "param": json.dumps(parameters, ensure_ascii=False)},
                headers={
                    "Referer": f"https://so.eastmoney.com/news/s?keyword={stock_code}",
                    "User-Agent": "Mozilla/5.0",
                },
                timeout=30,
            )
            response.raise_for_status()
            body = response.text.strip()
            payload = json.loads(body[body.index("(") + 1:body.rindex(")")])
            rows = payload["result"]["cmsArticleWebOld"]
            if payload.get("code") != 0 or not isinstance(rows, list):
                raise ValueError("upstream response is not available")
        except Exception as exc:
            raise StockNewsFetchError(f"AKShare 个股新闻获取失败：{type(exc).__name__}") from exc
        normalized = []
        for row in rows:
            article_id = _text(row.get("code"))
            normalized.append({
                "关键词": stock_code,
                "新闻标题": re.sub(r"</?em>", "", _text(row.get("title"))),
                "新闻内容": re.sub(r"</?em>", "", _text(row.get("content"))),
                "发布时间": _text(row.get("date")),
                "文章来源": _text(row.get("mediaName")),
                "新闻链接": f"https://finance.eastmoney.com/a/{article_id}.html" if article_id.isdigit() else "",
            })
        normalized.sort(key=lambda row: row["发布时间"], reverse=True)
        return normalized

    def fetch(self, stock_code: str, limit: int = 100) -> StockNewsFetchResult:
        if not re.fullmatch(r"\d{6}", stock_code):
            raise StockNewsFetchError("股票代码必须为六位数字")
        if not 1 <= limit <= 100:
            raise StockNewsFetchError("单次采集数量必须在 1–100 之间")
        rows = self._rows(stock_code, limit)
        records = []
        errors = []
        collected_at = utc_now()
        for index, row in enumerate(rows):
            try:
                records.append(parse_stock_news_item(row, stock_code, collected_at))
            except (StockNewsParseError, ValueError) as exc:
                errors.append(f"item[{index}]：{exc}")
        return StockNewsFetchResult(records, errors, len(rows))


class AkShareStockNewsService:
    def __init__(self, store, client=None, companies=None):
        self.store = store
        self.client = client or AkShareStockNewsClient()
        self.companies = companies

    def collect(self, stock_code: str, limit: int = 100, company=None) -> CollectionRun:
        if not re.fullmatch(r"\d{6}", stock_code):
            raise ValueError("股票代码必须为六位数字")
        if company is not None and company.stock_code != stock_code:
            raise ValueError("关注企业与采集股票代码不一致")
        if company is None and self.companies is not None:
            company = self.companies.get(stock_code)
        run = CollectionRun(
            run_id=uuid4().hex,
            source_id=STOCK_NEWS_SOURCE.source_id,
            feed_id=STOCK_NEWS_SOURCE.feed_id,
            started_at=utc_now(),
            status="running",
            limitations=[STOCK_NEWS_SOURCE.provenance_notes, f"本次查询股票代码：{stock_code}。"],
        )
        self.store.start_run(run)
        try:
            fetched = self.client.fetch(stock_code, limit)
        except StockNewsFetchError as exc:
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
                outcome = self.store.upsert(record)
                outcomes[outcome] += 1
                if company is not None and self.companies is not None:
                    self.companies.associate(company, record)
            except Exception as exc:
                errors.append(f"{record.canonical_url}：保存或企业关联失败 {type(exc).__name__}")
        accepted = sum(outcomes.values())
        limitations = list(run.limitations)
        if fetched.fetched_count == 0:
            limitations.append("上游本次返回 0 条材料；未生成替代新闻。")
        if fetched.not_collected_count:
            limitations.append(
                f"按用户请求上限，另有 {fetched.not_collected_count} 条有效记录本次未采集；这不属于失败。"
            )
        if errors and fetched.fetched_count > accepted:
            limitations.append("部分上游记录因元数据、安全校验或保存失败未入库，详见错误列表。")
        status = "available"
        if errors and accepted == 0:
            status = "error"
        elif errors:
            status = "partial"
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

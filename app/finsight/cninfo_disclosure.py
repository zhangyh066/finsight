from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

from app.config import settings
from app.finsight.models import CollectionRun, NewsItem, SourceConfig
from app.finsight.rss import canonicalize_url, clean_text, parse_published_at
from app.schemas import utc_now
from app.services.deduplication import content_fingerprint


CNINFO_SOURCE = SourceConfig(
    source_id="cninfo",
    feed_id="cninfo_disclosure",
    name="巨潮资讯·上市公司公告",
    publisher="巨潮资讯",
    source_type="exchange_disclosure",
    feed_url="https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search",
    allowed_item_hosts=frozenset({"www.cninfo.com.cn"}),
    excerpt_chars=4000,
    max_items=20,
    provenance_notes=(
        "通过现有 AKShare 只读查询巨潮公告，并构造同源静态 PDF 地址核对正文；"
        "只保存必要片段，不推断全文转载、商业化使用或来源独立核实授权。"
    ),
)
PARSER_VERSION = "cninfo-disclosure-v1"
PDF_HOST = "static.cninfo.com.cn"


class DisclosureError(RuntimeError):
    pass


@dataclass(frozen=True)
class DisclosureFetchResult:
    records: list[NewsItem]
    errors: list[str]
    fetched_count: int
    not_collected_count: int = 0
    metadata_only_count: int = 0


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


def document_type(title: str) -> str:
    if "半年度报告" in title:
        return "interim_report"
    if "年度报告" in title:
        return "annual_report"
    if "第一季度报告" in title or "一季度报告" in title or "第三季度报告" in title or "三季度报告" in title:
        return "quarterly_report"
    if "H股公告" in title or "H 股公告" in title:
        return "h_share_announcement"
    return "temporary_announcement"


def reporting_period(title: str) -> str | None:
    match = re.search(r"(20\d{2})年(\d{1,2})月(?:\d{1,2}日)?", title)
    if match:
        return f"{match.group(1)}-{int(match.group(2)):02d}"
    match = re.search(r"(20\d{2})年", title)
    if match and "季度" in title:
        quarter = "1" if "一季度" in title or "第一季度" in title else "3" if "三季度" in title or "第三季度" in title else None
        if quarter:
            return f"{match.group(1)}Q{quarter}"
    return match.group(1) if match else None


def parse_cninfo_item(row: Mapping[str, Any], collected_at: datetime) -> NewsItem:
    title = clean_text(_text(row.get("公告标题")))
    if not title:
        raise ValueError("公告标题为空")
    raw_url = _text(row.get("公告链接"))
    canonical_url = canonicalize_url(raw_url, CNINFO_SOURCE)
    announcement_ids = parse_qs(urlsplit(canonical_url).query).get("announcementId", [])
    if len(announcement_ids) != 1 or not re.fullmatch(r"\d{6,20}", announcement_ids[0]):
        raise ValueError("公告缺少有效 announcementId")
    announcement_id = announcement_ids[0]
    published_at, precision = parse_published_at(
        _text(row.get("公告时间")), CNINFO_SOURCE.default_timezone
    )
    publisher = clean_text(_text(row.get("简称")))
    if not publisher:
        raise ValueError("公告发布主体简称缺失")
    document_url = None
    limitations = [CNINFO_SOURCE.provenance_notes]
    if published_at:
        document_url = (
            f"https://{PDF_HOST}/finalpage/{published_at.astimezone(ZoneInfo(CNINFO_SOURCE.default_timezone)).date().isoformat()}/"
            f"{announcement_id}.PDF"
        )
    else:
        limitations.append("公告发布时间缺失，未构造 PDF 地址，也未使用采集时间替代。")
    return NewsItem(
        news_id="news:" + hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:24],
        source_id=CNINFO_SOURCE.source_id,
        feed_id=CNINFO_SOURCE.feed_id,
        source_name=CNINFO_SOURCE.name,
        publisher=publisher,
        source_type=CNINFO_SOURCE.source_type,
        title=title,
        content="",
        content_scope="metadata_only",
        original_url=canonical_url,
        canonical_url=canonical_url,
        source_item_id=announcement_id,
        published_at=published_at,
        published_at_precision=precision,
        collected_at=collected_at,
        processing_status="partial",
        parser_version=PARSER_VERSION,
        document_type=document_type(title),
        document_id=announcement_id,
        document_url=document_url,
        reporting_period=reporting_period(title),
        limitations=limitations,
    )


def with_pdf_content(record: NewsItem, text: str, error: str | None = None) -> NewsItem:
    content = clean_text(text)[:CNINFO_SOURCE.excerpt_chars].rstrip()
    truncated = len(clean_text(text)) > CNINFO_SOURCE.excerpt_chars
    limitations = list(record.limitations)
    if content:
        if truncated:
            limitations.append(f"PDF 正文仅保存前 {CNINFO_SOURCE.excerpt_chars} 字符，不能解释为完整公告覆盖。")
    else:
        limitations.append(
            f"PDF 正文不可用（{error or 'empty_text'}）；仅保留公告元数据与原文链接，不执行正文模型分析。"
        )
    return record.model_copy(update={
        "content": content,
        "content_scope": "excerpt" if content else "metadata_only",
        "content_hash": content_fingerprint(content) if content else None,
        "processing_status": "collected" if content and record.published_at else "partial",
        "limitations": limitations,
    })


class CninfoPdfDownloader:
    def __init__(self, timeout=30, max_bytes=20_000_000, transport=None):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.transport = transport

    def fetch(self, url: str) -> bytes:
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != PDF_HOST or parsed.username or parsed.password:
            raise DisclosureError("pdf_url_not_allowed")
        try:
            with httpx.Client(
                timeout=self.timeout,
                transport=self.transport,
                trust_env=False,
                follow_redirects=False,
                headers={"User-Agent": "FinSight/0.1 (official disclosure research)", "Accept": "application/pdf"},
            ) as client:
                with client.stream("GET", url) as response:
                    if 300 <= response.status_code < 400:
                        raise DisclosureError("pdf_redirect_not_allowed")
                    response.raise_for_status()
                    chunks = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > self.max_bytes:
                            raise DisclosureError("pdf_too_large")
                        chunks.append(chunk)
        except DisclosureError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            raise DisclosureError(type(exc).__name__) from exc
        payload = b"".join(chunks)
        if not payload.startswith(b"%PDF"):
            raise DisclosureError("invalid_pdf_signature")
        return payload


class CninfoPdfExtractor:
    def __init__(self, python_path: Path | None = None, timeout=90, runner=None):
        self.python_path = Path(python_path or settings.mineru_python)
        self.timeout = timeout
        self.runner = runner or subprocess.run
        self.worker_path = Path(__file__).with_name("disclosure_pdf_worker.py")

    def extract(self, payload: bytes) -> dict:
        if not self.python_path.is_file():
            raise DisclosureError("pdf_python_missing")
        root = Path(__file__).resolve().parent.parent.parent
        environment = os.environ.copy()
        environment.update({
            "PYTHONPATH": str(root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "CUDA_VISIBLE_DEVICES": "",
        })
        for key in list(environment):
            if key.startswith("RAG_LLM_") or key in {"OPENAI_API_KEY", "LANGCHAIN_TRACING_V2"}:
                environment.pop(key, None)
        completed = self.runner(
            [str(self.python_path), "-u", str(self.worker_path)],
            cwd=root,
            env=environment,
            input=json.dumps({"pdf_base64": base64.b64encode(payload).decode("ascii")}),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=self.timeout,
            check=False,
        )
        try:
            result = json.loads(completed.stdout.strip())
        except ValueError as exc:
            raise DisclosureError("pdf_worker_invalid_response") from exc
        if completed.returncode != 0 or "error" in result:
            raise DisclosureError("pdf_extraction_failed")
        if result.get("llm_called") is not False:
            raise DisclosureError("llm_boundary_violation")
        return result


class CninfoDisclosureClient:
    def __init__(self, module=None, downloader=None, extractor=None):
        self.module = module
        self.downloader = downloader or CninfoPdfDownloader()
        self.extractor = extractor or CninfoPdfExtractor()

    def fetch(self, stock_code: str, limit=10, start_date=None, end_date=None) -> DisclosureFetchResult:
        if not re.fullmatch(r"\d{6}", stock_code):
            raise DisclosureError("股票代码必须为六位数字")
        if not 1 <= limit <= 20:
            raise DisclosureError("单次公告采集数量必须在 1–20 之间")
        if self.module is None:
            try:
                import akshare as ak
            except ImportError as exc:
                raise DisclosureError("akshare_missing") from exc
            self.module = ak
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        end_date = end_date or today.strftime("%Y%m%d")
        start_date = start_date or (today - timedelta(days=45)).strftime("%Y%m%d")
        try:
            datetime.strptime(start_date, "%Y%m%d")
            datetime.strptime(end_date, "%Y%m%d")
        except ValueError as exc:
            raise DisclosureError("公告日期必须为有效的 YYYYMMDD") from exc
        if start_date > end_date:
            raise DisclosureError("公告开始日期不能晚于结束日期")
        try:
            frame = self.module.stock_zh_a_disclosure_report_cninfo(
                symbol=stock_code,
                market="沪深京",
                start_date=start_date,
                end_date=end_date,
            )
            rows = frame.to_dict(orient="records")
        except Exception as exc:
            raise DisclosureError(f"cninfo_query_failed:{type(exc).__name__}") from exc
        rows.sort(key=lambda row: _text(row.get("公告时间")), reverse=True)
        selected = rows[:limit]
        records = []
        errors = []
        metadata_only_count = 0
        collected_at = utc_now()
        for index, row in enumerate(selected):
            try:
                record = parse_cninfo_item(row, collected_at)
            except (ValueError, TypeError) as exc:
                errors.append(f"item[{index}]：{type(exc).__name__}")
                continue
            try:
                if record.document_url is None:
                    raise DisclosureError("published_at_missing")
                payload = self.downloader.fetch(str(record.document_url))
                result = self.extractor.extract(payload)
                record = with_pdf_content(record, result.get("text", ""))
            except Exception as exc:
                record = with_pdf_content(record, "", type(exc).__name__)
            if record.content_scope == "metadata_only":
                metadata_only_count += 1
            records.append(record)
        return DisclosureFetchResult(
            records=records,
            errors=errors,
            fetched_count=len(rows),
            not_collected_count=max(0, len(rows) - len(selected)),
            metadata_only_count=metadata_only_count,
        )


class CninfoDisclosureService:
    def __init__(self, store, companies=None, client=None):
        self.store = store
        self.companies = companies
        self.client = client or CninfoDisclosureClient()

    def collect(self, stock_code: str, limit=10, start_date=None, end_date=None) -> CollectionRun:
        company = self.companies.get(stock_code) if self.companies is not None else None
        run = CollectionRun(
            run_id=uuid4().hex,
            source_id=CNINFO_SOURCE.source_id,
            feed_id=CNINFO_SOURCE.feed_id,
            started_at=utc_now(),
            status="running",
            limitations=[CNINFO_SOURCE.provenance_notes, f"本次巨潮公告查询股票代码：{stock_code}。"],
        )
        self.store.start_run(run)
        try:
            fetched = self.client.fetch(stock_code, limit, start_date, end_date)
        except DisclosureError as exc:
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
                errors.append(f"{record.document_id or record.news_id}：{type(exc).__name__}")
        accepted = sum(outcomes.values())
        limitations = list(run.limitations)
        if fetched.fetched_count == 0:
            limitations.append("本次日期范围没有返回公告，未生成替代材料。")
        if fetched.not_collected_count:
            limitations.append(f"按本次上限，另有 {fetched.not_collected_count} 份公告未采集，不属于失败。")
        if fetched.metadata_only_count:
            limitations.append(f"{fetched.metadata_only_count} 份公告仅保存元数据，正文分析覆盖不得按元数据数量计算。")
        if errors:
            limitations.append("部分公告因元数据、安全校验或保存失败未入库，详见结构化错误。")
        status = "available"
        if errors and accepted == 0:
            status = "error"
        elif errors or fetched.metadata_only_count:
            status = "partial"
        return self.store.finish_run(run.model_copy(update={
            "finished_at": utc_now(),
            "status": status,
            "fetched_count": fetched.fetched_count,
            "accepted_count": accepted,
            "inserted_count": outcomes["inserted"],
            "updated_count": outcomes["updated"],
            "unchanged_count": outcomes["unchanged"],
            "error_count": len(errors),
            "errors": errors,
            "limitations": limitations,
        }))

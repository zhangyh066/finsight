import hashlib
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from app.finsight.models import NewsItem, SourceConfig
from app.services.deduplication import content_fingerprint, normalize_content


PARSER_VERSION = "finsight-rss-v1"


class FeedParseError(ValueError):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in {"script", "style", "noscript"}:
            self.ignored_depth += 1
        elif not self.ignored_depth and tag.lower() in {"p", "br", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag.lower() in {"script", "style", "noscript"} and self.ignored_depth:
            self.ignored_depth -= 1
        elif not self.ignored_depth and tag.lower() in {"p", "div", "li", "tr"}:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.ignored_depth:
            self.parts.append(data)


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _TextExtractor()
    parser.feed(value)
    parser.close()
    return " ".join("".join(parser.parts).split())


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child(element, names: set[str]):
    for child in element:
        if _local_name(child.tag) in names:
            return child
    return None


def _child_text(element, names: set[str]) -> str:
    child = _child(element, names)
    if child is None:
        return ""
    return "".join(child.itertext()).strip()


def canonicalize_url(raw_url: str, source: SourceConfig) -> str:
    if not raw_url.strip():
        raise FeedParseError("新闻链接为空")
    parsed = urlsplit(urljoin(str(source.feed_url), raw_url.strip()))
    if parsed.scheme not in {"http", "https"}:
        raise FeedParseError("新闻链接只允许 HTTP/HTTPS")
    if parsed.username or parsed.password:
        raise FeedParseError("新闻链接不得包含凭据")
    host = (parsed.hostname or "").lower()
    if host not in source.allowed_item_hosts or parsed.port not in {None, 80, 443}:
        raise FeedParseError(f"新闻链接主机不在来源白名单：{host}")
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"spm", "scm"}
    ]
    netloc = host
    if parsed.port is not None:
        netloc += f":{parsed.port}"
    return urlunsplit((parsed.scheme, netloc, parsed.path or "/", urlencode(query), ""))


def parse_published_at(value: str, timezone_name: str) -> tuple[datetime | None, str]:
    value = value.strip()
    if not value:
        return None, "missing"
    parsed = None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None, "missing"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    precision = "date" if re.fullmatch(r"\d{4}[-/]?\d{2}[-/]?\d{2}", value) else "datetime"
    return parsed.astimezone(timezone.utc), precision


def _link(element) -> str:
    link = _child(element, {"link"})
    if link is None:
        return ""
    if link.get("href"):
        return link.get("href", "")
    return "".join(link.itertext()).strip()


def parse_feed(payload: bytes, source: SourceConfig, collected_at: datetime) -> tuple[list[NewsItem], list[str], int]:
    try:
        root = ElementTree.fromstring(payload)
    except (ElementTree.ParseError, ValueError) as exc:
        raise FeedParseError(f"RSS/XML 解析失败：{type(exc).__name__}") from exc
    elements = [element for element in root.iter() if _local_name(element.tag) in {"item", "entry"}]
    records = []
    errors = []
    for index, element in enumerate(elements[:source.max_items]):
        try:
            title = clean_text(_child_text(element, {"title"}))
            if not title:
                raise FeedParseError("标题为空")
            canonical_url = canonicalize_url(_link(element), source)
            source_item_id = (
                _child_text(element, {"docid"})
                or _child_text(element, {"guid"})
                or _child_text(element, {"id"})
                or None
            )
            raw_content = _child_text(element, {"content", "encoded", "description", "summary"})
            content = clean_text(raw_content)
            truncated = len(content) > source.excerpt_chars
            content = content[:source.excerpt_chars].rstrip()
            published_at, precision = parse_published_at(
                _child_text(element, {"pubdate", "pubtime", "published", "updated", "date"}),
                source.default_timezone,
            )
            author = clean_text(_child_text(element, {"author", "creator"})) or None
            limitations = ["仅保存来源 feed 提供的必要内容或摘要，不表示完整正文或全文转载授权。"]
            if truncated:
                limitations.append(f"内容按来源权限截取前 {source.excerpt_chars} 字符。")
            if published_at is None:
                limitations.append("来源发布时间缺失或无法解析，未使用采集时间替代。")
            if not content:
                limitations.append("feed 未提供可用正文或摘要，仅保存元数据与链接。")
            record = NewsItem(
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
                source_item_id=source_item_id,
                author=author,
                published_at=published_at,
                published_at_precision=precision,
                collected_at=collected_at,
                content_hash=content_fingerprint(content) if content else None,
                processing_status="collected" if content and published_at else "partial",
                parser_version=PARSER_VERSION,
                limitations=limitations,
            )
            records.append(record)
        except (FeedParseError, ValueError) as exc:
            errors.append(f"item[{index}]：{exc}")
    return records, errors, len(elements)


def semantic_identity(record: NewsItem) -> tuple:
    return (
        record.title,
        normalize_content(record.content),
        record.published_at,
        record.source_item_id,
        record.author,
        record.content_scope,
    )

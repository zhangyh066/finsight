import hashlib
import re
import unicodedata
from difflib import SequenceMatcher
from typing import TypeVar

from app.schemas import EventCandidate, NewsArticle


NUMBER_PATTERN = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(?:%|％|亿元|万元|元|GWh|万辆|项|座|天|年|月|日)?",
    re.IGNORECASE,
)
REVISION_MARKERS = {"修订", "更正", "补充", "进展", "更新", "后续"}


def normalize_content(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(normalized.split())


def content_fingerprint(text: str) -> str:
    return hashlib.sha256(normalize_content(text).encode("utf-8")).hexdigest()


def normalize_title(title: str) -> str:
    normalized = unicodedata.normalize("NFKC", title).casefold()
    return "".join(character for character in normalized if character.isalnum())


def title_identity(title: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())


NewsRecord = TypeVar("NewsRecord")


def deduplicate_news_by_title(records: list[NewsRecord]) -> list[NewsRecord]:
    unique = []
    seen = set()
    for record in records:
        key = title_identity(record.title)
        if key and key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


def title_similarity(left: str, right: str) -> float:
    left_normalized = normalize_title(left)
    right_normalized = normalize_title(right)
    if not left_normalized or not right_normalized:
        return 0.0
    return SequenceMatcher(None, left_normalized, right_normalized).ratio()


def numeric_signature(text: str) -> set[str]:
    return {
        match.group(0).replace(",", "").replace(" ", "").replace("％", "%").casefold()
        for match in NUMBER_PATTERN.finditer(normalize_content(text))
    }


def assess_event_candidate(left: NewsArticle, right: NewsArticle) -> EventCandidate | None:
    if left.news_id == right.news_id or left.company_id != right.company_id:
        return None
    similarity = title_similarity(left.title, right.title)
    if similarity < 0.88:
        return None
    days = abs((left.published_at - right.published_at).days)
    if days > 7:
        return None

    reasons = event_conflict_reasons(left, right)
    return EventCandidate(
        left_news_id=left.news_id,
        right_news_id=right.news_id,
        title_similarity=round(similarity, 6),
        status="needs_review" if reasons else "candidate",
        reasons=reasons,
    )


def event_conflict_reasons(left: NewsArticle, right: NewsArticle) -> list[str]:
    reasons = []
    if left.document_id and right.document_id and left.document_id != right.document_id:
        reasons.append("公告编号不同")
    if left.case_number and right.case_number and left.case_number != right.case_number:
        reasons.append("案号不同")
    if left.reporting_period and right.reporting_period and left.reporting_period != right.reporting_period:
        reasons.append("报告期不同")
    left_markers = {marker for marker in REVISION_MARKERS if marker in left.title}
    right_markers = {marker for marker in REVISION_MARKERS if marker in right.title}
    if left_markers != right_markers:
        reasons.append("包含不同的修订或后续进展标记")
    left_numbers = numeric_signature(left.text)
    right_numbers = numeric_signature(right.text)
    if left_numbers and right_numbers and left_numbers != right_numbers:
        reasons.append("正文数字或单位不一致")
    return reasons

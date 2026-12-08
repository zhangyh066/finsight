import hashlib
import re

from app.finsight.models import (
    CompanyNewsItem,
    CompanyWatchItem,
    EvidenceComparison,
    NumericAssertion,
)
from app.services.numeric import normalize_numeric, rounding_match
from app.services.question_parser import METRIC_ALIASES


EXTENDED_METRICS = {
    "buyback_amount": ["回购金额", "累计回购", "回购耗资", "耗资"],
    "market_share": ["市场份额", "市占率", "份额"],
    "fund_flow": ["资金净流入", "资金净流出", "主力资金"],
}
ALIAS_GROUPS = {**METRIC_ALIASES, **EXTENDED_METRICS}
NUMBER_WITH_UNIT = re.compile(r"([+-]?\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|千元|元|%|％)")
REVISION_TERMS = ("修订", "更正", "更新后", "调整后")


def _segments(text: str):
    return [
        match.group(0)
        for match in re.finditer(r"[^。；\n]+[。；]?", text)
        if match.group(0).strip()
    ]


def extract_assertions(company: CompanyWatchItem | str, item: CompanyNewsItem) -> list[NumericAssertion]:
    record = item.news
    text = f"{record.title}\n{record.content}"
    subject = company.display_name if isinstance(company, CompanyWatchItem) else company
    evidence_id = f"news:{record.news_id}:article"
    assertions = []
    for raw in _segments(text):
        metrics = [metric for metric, aliases in ALIAS_GROUPS.items() if any(alias in raw for alias in aliases)]
        if not metrics:
            continue
        numeric = NUMBER_WITH_UNIT.search(raw)
        if numeric is None:
            continue
        years = set(re.findall(r"20\d{2}", raw))
        period = next(iter(years)) if len(years) == 1 else None
        leading = len(raw) - len(raw.lstrip())
        quote = raw.strip()
        quote_start = text.index(raw) + leading
        for metric in metrics:
            percentage_metric = (
                metric == "market_share"
                or any(term in metric for term in ("margin", "yoy", "ratio", "growth", "roe", "roa"))
            )
            expected_units = {"%", "％"} if percentage_metric else {"元", "千元", "万元", "亿元"}
            numeric = next(
                (match for match in NUMBER_WITH_UNIT.finditer(raw) if match.group(2) in expected_units),
                None,
            )
            if numeric is None:
                continue
            assertions.append(NumericAssertion(
                subject=subject,
                metric=metric,
                value=numeric.group(1),
                unit=numeric.group(2),
                period=period,
                evidence_id=evidence_id,
                quote_start=quote_start,
                quote_end=quote_start + len(quote),
                published_at=record.published_at,
                revision_hint=any(term in raw for term in REVISION_TERMS),
            ))
    return assertions


def compare_assertions(left: NumericAssertion, right: NumericAssertion) -> EvidenceComparison:
    left_normalized = normalize_numeric(left.value, left.unit)
    right_normalized = normalize_numeric(right.value, right.unit)
    normalized_text = lambda item: f"{item[0]} {item[1]}" if item else None
    kind = "incomparable"
    limitations = ["缺少可比较的主体、指标、期间或单位上下文。"]
    if left.subject == "unknown" or right.subject == "unknown":
        kind = "incomparable"
        limitations = ["无法确认材料所属主体，不执行数值一致性判断。"]
    elif left.subject != right.subject:
        kind = "subject_mismatch"
        limitations = ["主体不同，不将数值差异解释为企业事实冲突。"]
    elif left.metric != right.metric or left.period is None or right.period is None:
        kind = "incomparable"
        limitations = ["指标不一致或报告期缺失，不执行一致性判断。"]
    elif left.period != right.period:
        if left.revision_hint or right.revision_hint:
            kind = "revision"
            limitations = ["材料包含修订或更新提示，但期间不同，按修订线索展示，不判直接冲突。"]
        else:
            kind = "period_mismatch"
            limitations = ["报告期不同，不将数值差异解释为矛盾。"]
    elif left_normalized is None or right_normalized is None:
        kind = "incomparable"
        limitations = ["数值或单位无法规范化，不执行一致性判断。"]
    elif left_normalized[1] != right_normalized[1]:
        kind = "unit_mismatch"
        limitations = ["指标量纲不同，不直接比较数值大小。"]
    elif left_normalized[0] == right_normalized[0]:
        kind = "same"
        limitations = ["规范化后数值一致，不表示事实已独立验证。"]
    elif rounding_match(
        left_normalized[0], left_normalized[2], right_normalized[0], right_normalized[2]
    ):
        kind = "rounded_match"
        limitations = ["差异可由精度或舍入解释，不视为事实冲突。"]
    elif left.revision_hint or right.revision_hint:
        kind = "revision"
        limitations = ["材料包含修订或更新提示，按修订线索展示，不按矛盾投票。"]
    else:
        kind = "numeric_conflict"
        limitations = ["同主体、指标和期间的规范化数值不同，并列核查，不判断哪一来源真实。"]
    identity = "|".join([
        kind, left.evidence_id, right.evidence_id, left.metric,
        left.value, left.unit, right.value, right.unit,
        str(left.period), str(right.period),
    ])
    return EvidenceComparison(
        comparison_id="comparison:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24],
        kind=kind,
        left=left,
        right=right,
        left_normalized=normalized_text(left_normalized),
        right_normalized=normalized_text(right_normalized),
        limitations=limitations,
    )


def compare_items(
    left_items: list[CompanyNewsItem],
    right_items: list[CompanyNewsItem],
    left_company: CompanyWatchItem | str,
    right_company: CompanyWatchItem | str | None = None,
    limit: int = 10,
) -> list[EvidenceComparison]:
    right_company = right_company or left_company
    left_assertions = [assertion for item in left_items for assertion in extract_assertions(left_company, item)]
    right_assertions = [assertion for item in right_items for assertion in extract_assertions(right_company, item)]
    comparisons = [
        compare_assertions(left, right)
        for left in left_assertions for right in right_assertions
        if left.evidence_id != right.evidence_id
        and (left_items is not right_items or left.evidence_id < right.evidence_id)
    ]
    priority = {
        "numeric_conflict": 0, "revision": 1, "unit_mismatch": 2,
        "rounded_match": 3, "same": 4, "period_mismatch": 5,
        "subject_mismatch": 6, "incomparable": 7,
    }
    comparisons.sort(key=lambda item: (
        priority[item.kind],
        item.left.evidence_id,
        item.right.evidence_id,
        item.comparison_id,
    ))
    unique = {item.comparison_id: item for item in comparisons}
    return sorted(unique.values(), key=lambda item: (
        priority[item.kind],
        item.left.evidence_id,
        item.right.evidence_id,
        item.comparison_id,
    ))[:limit]

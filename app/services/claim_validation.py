import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from itertools import combinations

from app.adapters.errors import AdapterError
from app.schemas import AtomicClaim, ClaimType, EvidenceItem, SupportStatus
from app.services.deduplication import normalize_content
from app.services.evidence_registry import EvidenceRegistry


SUPPORTED_RULES = {"year_over_year_delta"}


class ClaimValidator:
    def __init__(self, registry: EvidenceRegistry):
        self.registry = registry

    def validate_many(self, claims: list[AtomicClaim]) -> list[AtomicClaim]:
        validated = [self.validate(claim) for claim in claims]
        return self._mark_conflicts(validated)

    def validate(self, claim: AtomicClaim) -> AtomicClaim:
        try:
            items = [self.registry.require(evidence_id) for evidence_id in claim.evidence_ids]
        except AdapterError as exc:
            return self._unknown_from_error(claim, exc.message)
        if claim.claim_type == ClaimType.unknown:
            limitations = claim.limitations or ["缺少支持材料"]
            return claim.model_copy(update={
                "support_status": SupportStatus.unsupported,
                "value": None,
                "limitations": limitations,
            })
        if not items:
            return self._unsupported(claim, "没有关联证据")
        if claim.claim_type == ClaimType.fact:
            return self._validate_fact(claim, items)
        if claim.claim_type == ClaimType.source_statement:
            return self._validate_source_statement(claim, items)
        if claim.claim_type == ClaimType.inference:
            return self._validate_inference(claim, items)
        return self._unsupported(claim, "未知结论类型")

    def _validate_fact(self, claim: AtomicClaim, items: list[EvidenceItem]) -> AtomicClaim:
        problems = []
        if not claim.company_id:
            problems.append("缺少 company_id")
        if claim.value is None:
            problems.append("事实值缺失")
        for item in items:
            if item.kind != "financial_metric" or item.source != "EFDW":
                problems.append(f"{item.evidence_id} 不是 EFDW 财务证据")
                continue
            if item.company_id != claim.company_id:
                problems.append("企业 ID 不一致")
            if item.evidence_id.rsplit(":", 1)[-1] != claim.predicate:
                problems.append("指标名称不一致")
            if item.period != claim.period:
                problems.append("报告期不一致")
            if item.unit != claim.unit:
                problems.append("单位不一致")
            if item.status.value != "available" or item.value is None:
                problems.append("EFDW 原始值不可用")
            elif not self._same_decimal(item.value, claim.value):
                problems.append("财务数值与 EFDW 原值不一致")
        if problems:
            return self._unsupported(claim, problems)
        return claim.model_copy(update={"support_status": SupportStatus.supported})

    def _validate_source_statement(self, claim: AtomicClaim, items: list[EvidenceItem]) -> AtomicClaim:
        problems = []
        if not isinstance(claim.value, str) or not claim.value.strip():
            problems.append("来源陈述必须包含精确文本")
        if claim.quote_start is None or claim.quote_end is None:
            problems.append("缺少原文 quote_start/quote_end")
        source_groups = []
        event_ids = set()
        for item in items:
            if item.kind not in {"news_article", "research_reference"}:
                problems.append(f"{item.evidence_id} 不是原始材料或研究参考")
                continue
            if not item.text:
                problems.append("材料文本缺失")
            if item.kind == "news_article":
                if not all([item.source, item.url, item.published_at]):
                    problems.append("原始材料来源、链接或日期不完整")
                if claim.company_id and item.company_id != claim.company_id:
                    problems.append("企业 ID 不一致")
                metadata = item.value if isinstance(item.value, dict) else {}
                if metadata.get("content_rights") in {"unknown", "metadata_only", None}:
                    problems.append("内容权限不允许使用正文")
                if metadata.get("content_scope") == "metadata_only":
                    problems.append("材料仅包含元数据")
                reporting_period = metadata.get("reporting_period")
                if claim.period and reporting_period and not self._same_period(claim.period, reporting_period):
                    problems.append("材料报告期不一致")
                if metadata.get("source_group_id"):
                    source_groups.append(metadata["source_group_id"])
                if metadata.get("event_id"):
                    event_ids.add(metadata["event_id"])
            elif not all([item.source, item.title, item.source_locator]):
                problems.append("研究参考的来源、文献名或索引位置不完整")
            if claim.quote_start is not None and claim.quote_end is not None and item.text:
                if claim.quote_end > len(item.text):
                    problems.append("原文引用位置超出正文")
                else:
                    quote = item.text[claim.quote_start:claim.quote_end]
                    if not quote or not isinstance(claim.value, str):
                        problems.append("原文引用为空")
                    elif normalize_content(quote) != normalize_content(claim.value):
                        problems.append("来源陈述与原文片段不一致")
        if problems:
            return self._unsupported(claim, problems)
        return claim.model_copy(update={
            "support_status": SupportStatus.supported,
            "source_group_ids": list(dict.fromkeys(source_groups)),
            "event_id": next(iter(event_ids)) if len(event_ids) == 1 else None,
            "limitations": list(dict.fromkeys([
                *claim.limitations,
                "来源陈述与原文片段一致，不代表事实已经独立证实",
                *(["学术研究方法参考，不是企业事实或近期行业证据"] if any(
                    item.kind == "research_reference" for item in items
                ) else []),
            ])),
        })

    def _validate_inference(self, claim: AtomicClaim, items: list[EvidenceItem]) -> AtomicClaim:
        if claim.rule_id not in SUPPORTED_RULES:
            return self._unsupported(claim, f"未注册的推断规则：{claim.rule_id}")
        if claim.rule_id == "year_over_year_delta":
            return self._validate_year_over_year_delta(claim, items)
        return self._unsupported(claim, "不支持的推断规则")

    def _validate_year_over_year_delta(self, claim: AtomicClaim, items: list[EvidenceItem]) -> AtomicClaim:
        if len(items) != 2:
            return self._unsupported(claim, "年度差值需要两个不同年度的 EFDW 指标")
        problems = []
        if not claim.company_id:
            problems.append("缺少 company_id")
        for item in items:
            if item.kind != "financial_metric" or item.source != "EFDW":
                problems.append("推断前提不是 EFDW 财务指标")
                continue
            if item.company_id != claim.company_id:
                problems.append("企业 ID 不一致")
            if item.evidence_id.rsplit(":", 1)[-1] != claim.predicate:
                problems.append("指标名称不一致")
            if item.unit != claim.unit:
                problems.append("单位不一致")
            if item.status.value != "available" or item.value is None:
                problems.append("推断前提存在 NULL")
        if problems:
            return self._unsupported(claim, problems)
        try:
            ordered = sorted(items, key=lambda item: int(item.period))
            if ordered[0].period == ordered[1].period:
                raise InvalidOperation
            expected_period = f"{ordered[0].period}->{ordered[1].period}"
            if claim.period != expected_period:
                problems.append("推断期间与两个证据年份不一致")
            expected = self._decimal(ordered[1].value) - self._decimal(ordered[0].value)
            if not self._same_decimal(expected, claim.value):
                problems.append("年度差值与 EFDW 输入不一致")
        except (InvalidOperation, TypeError, ValueError):
            problems.append("推断年份或数值无效")
        if problems:
            return self._unsupported(claim, problems)
        return claim.model_copy(update={
            "support_status": SupportStatus.supported,
            "limitations": list(dict.fromkeys([
                *claim.limitations,
                "仅为确定性年度差值，不构成因果关系",
            ])),
        })

    def _mark_conflicts(self, claims: list[AtomicClaim]) -> list[AtomicClaim]:
        groups = defaultdict(list)
        for index, claim in enumerate(claims):
            if claim.support_status != SupportStatus.supported:
                continue
            if claim.claim_type not in {ClaimType.fact, ClaimType.source_statement}:
                continue
            key = (claim.company_id, claim.subject, claim.predicate, claim.period)
            groups[key].append((index, claim))
        result = list(claims)
        for group in groups.values():
            for (left_index, left), (right_index, right) in combinations(group, 2):
                left_normalized = self._normalize_numeric(
                    left.comparison_value if left.comparison_value is not None else left.value,
                    left.comparison_unit if left.comparison_unit is not None else left.unit,
                )
                right_normalized = self._normalize_numeric(
                    right.comparison_value if right.comparison_value is not None else right.value,
                    right.comparison_unit if right.comparison_unit is not None else right.unit,
                )
                if not left_normalized or not right_normalized:
                    continue
                left_value, left_unit, left_precision = left_normalized
                right_value, right_unit, right_precision = right_normalized
                if left_unit != right_unit or left_value == right_value:
                    continue
                if self._rounding_match(
                    left_value, left_precision, right_value, right_precision
                ):
                    for index in (left_index, right_index):
                        result[index] = result[index].model_copy(update={
                            "limitations": list(dict.fromkeys([
                                *result[index].limitations,
                                "来源数值精度或舍入不同，按原值展示，不视为事实冲突",
                            ]))
                        })
                    continue
                for index, other in ((left_index, right), (right_index, left)):
                    result[index] = result[index].model_copy(update={
                        "support_status": SupportStatus.conflicting,
                        "limitations": list(dict.fromkeys([
                            *result[index].limitations,
                            f"同主体、指标和期间的来源数值存在冲突：{other.claim_id}",
                        ])),
                    })
        return result

    @staticmethod
    def _unsupported(claim: AtomicClaim, reasons: str | list[str]) -> AtomicClaim:
        reasons = [reasons] if isinstance(reasons, str) else reasons
        return claim.model_copy(update={
            "support_status": SupportStatus.unsupported,
            "limitations": list(dict.fromkeys([*claim.limitations, *reasons])),
        })

    @staticmethod
    def _unknown_from_error(claim: AtomicClaim, reason: str) -> AtomicClaim:
        return claim.model_copy(update={
            "claim_type": ClaimType.unknown,
            "support_status": SupportStatus.unsupported,
            "value": None,
            "unit": None,
            "evidence_ids": [],
            "source_group_ids": [],
            "event_id": None,
            "rule_id": None,
            "quote_start": None,
            "quote_end": None,
            "limitations": list(dict.fromkeys([*claim.limitations, reason])),
        })

    @staticmethod
    def _same_period(left: str, right: str) -> bool:
        if left == right:
            return True
        left_years = re.findall(r"20\d{2}", left)
        right_years = re.findall(r"20\d{2}", right)
        return bool(left_years and right_years and left_years == right_years)

    @staticmethod
    def _decimal(value) -> Decimal:
        if value is None or isinstance(value, bool):
            raise InvalidOperation
        return Decimal(str(value).replace(",", ""))

    @classmethod
    def _same_decimal(cls, left, right) -> bool:
        try:
            return cls._decimal(left) == cls._decimal(right)
        except (InvalidOperation, TypeError, ValueError):
            return False

    @classmethod
    def _normalize_numeric(cls, value, unit) -> tuple[Decimal, str, int] | None:
        try:
            original = cls._decimal(value)
        except (InvalidOperation, TypeError, ValueError):
            return None
        normalized_unit = unit or ""
        if normalized_unit in {"元", "千元", "万元", "亿元"}:
            factors = {
                "元": (Decimal("1"), 0),
                "千元": (Decimal("1000"), 3),
                "万元": (Decimal("10000"), 4),
                "亿元": (Decimal("100000000"), 8),
            }
            factor, exponent = factors[normalized_unit]
            return original * factor, "元", original.as_tuple().exponent + exponent
        if normalized_unit in {"%", "％"}:
            return original / Decimal("100"), "ratio", original.as_tuple().exponent - 2
        return original, normalized_unit, original.as_tuple().exponent

    @staticmethod
    def _rounding_match(
        left: Decimal,
        left_precision: int,
        right: Decimal,
        right_precision: int,
    ) -> bool:
        precision = max(left_precision, right_precision)
        quantum = Decimal("1").scaleb(precision)
        return (
            left.quantize(quantum, rounding=ROUND_HALF_UP)
            == right.quantize(quantum, rounding=ROUND_HALF_UP)
        )

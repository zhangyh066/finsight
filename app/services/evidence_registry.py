import hashlib
import json
from typing import Any, Iterable

from app.adapters.errors import AdapterError
from app.schemas import (
    AtomicClaim,
    ClaimType,
    EvidenceItem,
    SupportStatus,
)


class EvidenceRegistry:
    def __init__(self, evidence: Iterable[EvidenceItem] | None = None):
        self._evidence: dict[str, EvidenceItem] = {}
        if evidence is not None:
            self.register_all(evidence)

    def register(self, item: EvidenceItem) -> EvidenceItem:
        if item.evidence_id in self._evidence:
            raise AdapterError(
                "EvidenceRegistry",
                "duplicate_evidence_id",
                f"证据 ID 重复：{item.evidence_id}",
            )
        self._evidence[item.evidence_id] = item
        return item

    def register_all(self, items: Iterable[EvidenceItem]) -> None:
        incoming = list(items)
        incoming_ids = [item.evidence_id for item in incoming]
        if len(incoming_ids) != len(set(incoming_ids)):
            raise AdapterError("EvidenceRegistry", "duplicate_evidence_id", "批量证据包含重复 ID")
        if set(incoming_ids) & set(self._evidence):
            raise AdapterError("EvidenceRegistry", "duplicate_evidence_id", "批量证据与注册表重复")
        for item in incoming:
            self._evidence[item.evidence_id] = item

    def require(self, evidence_id: str, expected_kind: str | None = None) -> EvidenceItem:
        item = self._evidence.get(evidence_id)
        if item is None:
            raise AdapterError(
                "EvidenceRegistry",
                "unknown_evidence_id",
                f"未注册的证据 ID：{evidence_id}",
            )
        if expected_kind is not None and item.kind != expected_kind:
            raise AdapterError(
                "EvidenceRegistry",
                "evidence_kind_mismatch",
                f"证据 {evidence_id} 类型为 {item.kind}，需要 {expected_kind}",
            )
        return item

    def cite(self, *evidence_ids: str) -> str:
        unique_ids = list(dict.fromkeys(evidence_ids))
        for evidence_id in unique_ids:
            self.require(evidence_id)
        return " " + " ".join(f"[{evidence_id}]" for evidence_id in unique_ids)

    def create_claim(
        self,
        *,
        claim_type: ClaimType,
        subject: str,
        predicate: str,
        company_id: str | None = None,
        value: Any = None,
        unit: str | None = None,
        period: str | None = None,
        evidence_ids: list[str] | None = None,
        support_status: SupportStatus = SupportStatus.unsupported,
        source_group_ids: list[str] | None = None,
        event_id: str | None = None,
        rule_id: str | None = None,
        quote_start: int | None = None,
        quote_end: int | None = None,
        comparison_value: Any = None,
        comparison_unit: str | None = None,
        limitations: list[str] | None = None,
    ) -> AtomicClaim:
        evidence_ids = list(evidence_ids or [])
        source_group_ids = list(source_group_ids or [])
        limitations = list(limitations or [])
        for evidence_id in evidence_ids:
            self.require(evidence_id)
        normalized = {
            "claim_type": claim_type.value,
            "subject": " ".join(subject.split()),
            "predicate": " ".join(predicate.split()),
            "company_id": company_id,
            "value": value,
            "unit": unit,
            "period": period,
            "evidence_ids": sorted(evidence_ids),
            "support_status": support_status.value,
            "source_group_ids": sorted(source_group_ids),
            "event_id": event_id,
            "rule_id": rule_id,
            "quote_start": quote_start,
            "quote_end": quote_end,
            "comparison_value": comparison_value,
            "comparison_unit": comparison_unit,
            "limitations": limitations,
        }
        identity = json.dumps(
            normalized,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        claim_id = "claim:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        return AtomicClaim(
            claim_id=claim_id,
            claim_type=claim_type,
            support_status=support_status,
            subject=normalized["subject"],
            predicate=normalized["predicate"],
            company_id=company_id,
            value=value,
            unit=unit,
            period=period,
            evidence_ids=evidence_ids,
            source_group_ids=source_group_ids,
            event_id=event_id,
            rule_id=rule_id,
            quote_start=quote_start,
            quote_end=quote_end,
            comparison_value=comparison_value,
            comparison_unit=comparison_unit,
            limitations=limitations,
        )

    def create_unknown(
        self,
        *,
        subject: str,
        predicate: str,
        reason: str,
        company_id: str | None = None,
        missing_materials: list[str] | None = None,
        evidence_ids: list[str] | None = None,
    ) -> AtomicClaim:
        return self.create_claim(
            claim_type=ClaimType.unknown,
            subject=subject,
            predicate=predicate,
            company_id=company_id,
            evidence_ids=evidence_ids or [],
            support_status=SupportStatus.unsupported,
            limitations=[reason, *(missing_materials or [])],
        )

    @property
    def allowed_ids(self) -> frozenset[str]:
        return frozenset(self._evidence)

    def list(self) -> list[EvidenceItem]:
        return list(self._evidence.values())

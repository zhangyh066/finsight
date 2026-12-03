import pytest
from pydantic import ValidationError

from app.adapters.errors import AdapterError
from app.schemas import ClaimType, EvidenceItem, SupportStatus
from app.services.evidence_registry import EvidenceRegistry


def evidence(evidence_id="efdw:300750:2025:roe", kind="financial_metric", value=0.1):
    return EvidenceItem(
        evidence_id=evidence_id,
        kind=kind,
        company_id="cn_share:300750",
        source="EFDW",
        source_locator="dws.firm_year_panel/test",
        title="测试证据",
        value=value,
        period="2025",
    )


def test_registry_cites_only_actual_ids_and_checks_evidence_kind():
    registry = EvidenceRegistry([evidence()])

    assert registry.cite("efdw:300750:2025:roe") == " [efdw:300750:2025:roe]"
    assert registry.cite("efdw:300750:2025:roe", "efdw:300750:2025:roe").count("[") == 1
    assert registry.require("efdw:300750:2025:roe", "financial_metric").value == 0.1
    with pytest.raises(AdapterError, match="未注册"):
        registry.cite("efdw:300750:2099:roe")
    with pytest.raises(AdapterError, match="类型"):
        registry.require("efdw:300750:2025:roe", "research_reference")


def test_duplicate_registration_is_rejected_without_partial_batch_write():
    registry = EvidenceRegistry([evidence()])

    with pytest.raises(AdapterError, match="重复"):
        registry.register(evidence())
    with pytest.raises(AdapterError, match="重复"):
        registry.register_all([evidence("efdw:300750:2024:roe"), evidence("efdw:300750:2024:roe")])

    assert registry.allowed_ids == {"efdw:300750:2025:roe"}


def test_claim_id_is_deterministic_and_claim_defaults_to_unsupported():
    registry = EvidenceRegistry([
        evidence(),
        evidence("efdw:300750:2024:roe", value=0.2),
    ])
    first = registry.create_claim(
        claim_type=ClaimType.fact,
        subject="宁德时代",
        predicate="ROE",
        value=0.1,
        period="2025",
        evidence_ids=["efdw:300750:2025:roe"],
    )
    same = registry.create_claim(
        claim_type=ClaimType.fact,
        subject=" 宁德时代 ",
        predicate="ROE",
        value=0.1,
        period="2025",
        evidence_ids=["efdw:300750:2025:roe"],
    )
    changed = registry.create_claim(
        claim_type=ClaimType.fact,
        subject="宁德时代",
        predicate="ROE",
        value=0.2,
        period="2025",
        evidence_ids=["efdw:300750:2025:roe"],
    )

    assert first.claim_id == same.claim_id
    assert first.claim_id != changed.claim_id
    assert first.support_status == SupportStatus.unsupported
    assert first.claim_id.startswith("claim:")


def test_unknown_claim_lists_missing_materials_without_inventing_evidence():
    registry = EvidenceRegistry()

    claim = registry.create_unknown(
        subject="宁德时代",
        predicate="近期监管风险",
        reason="缺少监管材料",
        missing_materials=["证监会处罚记录", "交易所监管信息"],
    )

    assert claim.claim_type == ClaimType.unknown
    assert claim.support_status == SupportStatus.unsupported
    assert claim.evidence_ids == []
    assert "证监会处罚记录" in claim.limitations


def test_claim_cannot_reference_unregistered_id():
    registry = EvidenceRegistry()

    with pytest.raises(AdapterError, match="未注册"):
        registry.create_claim(
            claim_type=ClaimType.fact,
            subject="宁德时代",
            predicate="ROE",
            value=9.99,
            evidence_ids=["efdw:300750:2099:roe"],
        )


def test_inference_rule_and_quote_span_constraints():
    registry = EvidenceRegistry([evidence()])
    inference = registry.create_claim(
        claim_type=ClaimType.inference,
        subject="宁德时代",
        predicate="指标变化",
        evidence_ids=["efdw:300750:2025:roe"],
        rule_id="year_over_year_change",
    )
    statement = registry.create_claim(
        claim_type=ClaimType.source_statement,
        subject="宁德时代",
        predicate="来源表述",
        evidence_ids=["efdw:300750:2025:roe"],
        quote_start=0,
        quote_end=5,
    )

    assert inference.rule_id == "year_over_year_change"
    assert statement.quote_end == 5
    with pytest.raises(ValidationError, match="rule_id"):
        registry.create_claim(
            claim_type=ClaimType.inference,
            subject="宁德时代",
            predicate="推断",
            evidence_ids=["efdw:300750:2025:roe"],
        )
    with pytest.raises(ValidationError, match="quote_end"):
        registry.create_claim(
            claim_type=ClaimType.source_statement,
            subject="宁德时代",
            predicate="来源表述",
            evidence_ids=["efdw:300750:2025:roe"],
            quote_end=5,
        )

from datetime import datetime, timezone

import pytest

from app.schemas import AtomicClaim, ClaimType, EvidenceItem, SupportStatus
from app.services.claim_validation import ClaimValidator
from app.services.evidence_registry import EvidenceRegistry


def financial(evidence_id, value, year=2025):
    return EvidenceItem(
        evidence_id=evidence_id,
        kind="financial_metric",
        company_id="cn_share:300750",
        source="EFDW",
        source_locator=f"dws.firm_year_panel/year={year}",
        title="ROE",
        value=value,
        unit="ratio",
        period=str(year),
    )


def material(evidence_id, text, rights="excerpt_only"):
    return EvidenceItem(
        evidence_id=evidence_id,
        kind="news_article",
        company_id="cn_share:300750",
        source="测试来源",
        source_locator=f"https://example.com/{evidence_id}",
        title="材料",
        text=text,
        url=f"https://example.com/{evidence_id}",
        published_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        value={
            "content_rights": rights,
            "content_scope": "excerpt" if rights == "excerpt_only" else "full_text",
            "source_group_id": "source_group:test",
            "event_id": "event:test",
        },
    )


def fact(registry, evidence_id, value, year=2025):
    return registry.create_claim(
        claim_type=ClaimType.fact,
        subject="宁德时代",
        company_id="cn_share:300750",
        predicate="roe",
        value=value,
        unit="ratio",
        period=str(year),
        evidence_ids=[evidence_id],
    )


def statement(registry, evidence_id, value, predicate="roe", unit=None, period=None):
    item = registry.require(evidence_id)
    start = item.text.index(value)
    return registry.create_claim(
        claim_type=ClaimType.source_statement,
        subject="宁德时代",
        company_id="cn_share:300750",
        predicate=predicate,
        value=value,
        unit=unit,
        period=period,
        evidence_ids=[evidence_id],
        quote_start=start,
        quote_end=start + len(value),
    )


def test_efdw_fact_requires_exact_company_metric_year_unit_and_value():
    registry = EvidenceRegistry([financial("efdw:300750:2025:roe", 0.1945988123473417)])
    validator = ClaimValidator(registry)

    supported = validator.validate(fact(registry, "efdw:300750:2025:roe", 0.1945988123473417))
    wrong_value = validator.validate(fact(registry, "efdw:300750:2025:roe", 0.2))
    wrong_year = validator.validate(fact(registry, "efdw:300750:2025:roe", 0.1945988123473417, 2024))
    wrong_unit = validator.validate(fact(
        registry, "efdw:300750:2025:roe", 0.1945988123473417
    ).model_copy(update={"unit": "元"}))

    assert supported.support_status == SupportStatus.supported
    assert wrong_value.support_status == SupportStatus.unsupported
    assert wrong_year.support_status == SupportStatus.unsupported
    assert wrong_unit.support_status == SupportStatus.unsupported


def test_unknown_evidence_is_downgraded_without_fake_value_or_reference():
    claim = AtomicClaim(
        claim_id="claim:" + "a" * 24,
        claim_type=ClaimType.fact,
        subject="宁德时代",
        company_id="cn_share:300750",
        predicate="roe",
        value=9.99,
        unit="ratio",
        period="2099",
        evidence_ids=["efdw:300750:2099:roe"],
    )

    result = ClaimValidator(EvidenceRegistry()).validate(claim)

    assert result.claim_type == ClaimType.unknown
    assert result.support_status == SupportStatus.unsupported
    assert result.value is None
    assert result.evidence_ids == []


def test_source_statement_requires_exact_quote_and_content_rights():
    registry = EvidenceRegistry([
        material("news:one:article", "宁德时代2025年营收增长。"),
        material("news:two:article", "宁德时代2025年营收增长。", rights="unknown"),
    ])
    validator = ClaimValidator(registry)
    supported = validator.validate(statement(registry, "news:one:article", "2025年营收增长"))
    wrong_quote = statement(registry, "news:one:article", "2025年营收增长").model_copy(update={
        "value": "2025年净利润增长",
    })
    restricted = validator.validate(statement(registry, "news:two:article", "2025年营收增长"))

    assert supported.support_status == SupportStatus.supported
    assert "不代表事实已经独立证实" in supported.limitations[-1]
    assert supported.source_group_ids == ["source_group:test"]
    assert supported.event_id == "event:test"
    assert validator.validate(wrong_quote).support_status == SupportStatus.unsupported
    assert restricted.support_status == SupportStatus.unsupported


def test_year_over_year_inference_uses_registered_rule_and_exact_inputs():
    registry = EvidenceRegistry([
        financial("efdw:300750:2024:roe", 0.1, 2024),
        financial("efdw:300750:2025:roe", 0.2, 2025),
    ])
    validator = ClaimValidator(registry)

    def inference(value, rule="year_over_year_delta"):
        return registry.create_claim(
            claim_type=ClaimType.inference,
            subject="宁德时代",
            company_id="cn_share:300750",
            predicate="roe",
            value=value,
            unit="ratio",
            period="2024->2025",
            evidence_ids=["efdw:300750:2024:roe", "efdw:300750:2025:roe"],
            rule_id=rule,
        )

    supported = validator.validate(inference("0.1"))
    wrong = validator.validate(inference("0.3"))
    unknown_rule = validator.validate(inference("0.1", "causal_prediction"))

    assert supported.support_status == SupportStatus.supported
    assert "不构成因果关系" in supported.limitations[-1]
    assert wrong.support_status == SupportStatus.unsupported
    assert unknown_rule.support_status == SupportStatus.unsupported


def test_numeric_conflicts_are_marked_without_source_voting():
    registry = EvidenceRegistry([
        financial("efdw:300750:2025:roe", 0.1),
        financial("efdw:media:2025:roe", 0.2),
    ])
    claims = [
        fact(registry, "efdw:300750:2025:roe", 0.1),
        fact(registry, "efdw:media:2025:roe", 0.2),
    ]

    results = ClaimValidator(registry).validate_many(claims)

    assert all(claim.support_status == SupportStatus.conflicting for claim in results)
    assert all("来源数值存在冲突" in claim.limitations[-1] for claim in results)


def test_rounding_precision_difference_is_not_false_conflict():
    registry = EvidenceRegistry([
        material("news:precise:article", "营收增长17.04"),
        material("news:rounded:article", "营收增长17"),
    ])
    claims = [
        statement(registry, "news:precise:article", "17.04", "revenue_growth", "%", "2025"),
        statement(registry, "news:rounded:article", "17", "revenue_growth", "%", "2025"),
    ]

    results = ClaimValidator(registry).validate_many(claims)

    assert all(claim.support_status == SupportStatus.supported for claim in results)
    assert all("精度或舍入不同" in claim.limitations[-1] for claim in results)


def test_money_unit_normalization_distinguishes_rounding_from_real_conflict():
    registry = EvidenceRegistry([
        material("news:official:article", "营业收入423701834"),
        material("news:rounded:article", "营业收入4237"),
        material("news:conflict:article", "营业收入4238"),
    ])
    official = statement(registry, "news:official:article", "423701834", "revenue", "千元", "2025")
    rounded = statement(registry, "news:rounded:article", "4237", "revenue", "亿元", "2025")
    conflicting = statement(registry, "news:conflict:article", "4238", "revenue", "亿元", "2025")

    compatible = ClaimValidator(registry).validate_many([official, rounded])
    incompatible = ClaimValidator(registry).validate_many([official, conflicting])

    assert all(claim.support_status == SupportStatus.supported for claim in compatible)
    assert incompatible[0].support_status == SupportStatus.conflicting
    assert incompatible[1].support_status == SupportStatus.conflicting


def test_unknown_claim_stays_unsupported_and_lists_missing_materials():
    registry = EvidenceRegistry()
    unknown = registry.create_unknown(
        subject="宁德时代",
        company_id="cn_share:300750",
        predicate="监管风险",
        reason="缺少监管材料",
        missing_materials=["监管处罚与交易所监管记录"],
    )

    result = ClaimValidator(registry).validate(unknown)

    assert result.claim_type == ClaimType.unknown
    assert result.support_status == SupportStatus.unsupported
    assert "监管处罚与交易所监管记录" in result.limitations

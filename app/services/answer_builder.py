from app.schemas import (
    AdapterIssue,
    AtomicClaim,
    ClaimType,
    CompanyProfile,
    DataStatus,
    EvidencePlan,
    ResearchAnswer,
    ResearchResponse,
    SourceCoverage,
    SupportStatus,
    ToolTrace,
)
from app.services.evidence_registry import EvidenceRegistry
from app.services.financial_metadata import METRIC_LABELS
from app.services.validation import CITATION_PATTERN


class AnswerBuilder:
    def __init__(self, registry: EvidenceRegistry):
        self.registry = registry

    def build(
        self,
        *,
        plan: EvidencePlan,
        profile: CompanyProfile | None,
        claims: list[AtomicClaim],
        coverage: SourceCoverage | None,
        tool_trace: list[ToolTrace],
        errors: list[AdapterIssue],
        limitations: list[str],
        trace_id: str,
    ) -> ResearchResponse:
        conflicts = [claim for claim in claims if claim.support_status == SupportStatus.conflicting]
        facts = [claim for claim in claims if claim.support_status == SupportStatus.supported and claim.claim_type == ClaimType.fact]
        statements = [claim for claim in claims if claim.support_status == SupportStatus.supported and claim.claim_type == ClaimType.source_statement]
        inferences = [claim for claim in claims if claim.support_status == SupportStatus.supported and claim.claim_type == ClaimType.inference]
        unknowns = [
            claim if claim.claim_type == ClaimType.unknown else self._as_unknown(claim)
            for claim in claims
            if claim.claim_type == ClaimType.unknown or claim.support_status == SupportStatus.unsupported
        ]
        status = self._status(plan, profile, facts, statements, inferences, conflicts, unknowns, errors)
        direct_answer = self._direct_answer(
            plan, profile, facts, statements, inferences, conflicts, unknowns
        )
        self._validate_citations(direct_answer, claims)
        answer = ResearchAnswer(
            direct_answer=direct_answer,
            facts=facts,
            source_statements=statements,
            inferences=inferences,
            conflicts=conflicts,
            unknowns=unknowns,
        )
        all_limitations = list(dict.fromkeys([
            *limitations,
            *(coverage.limitations if coverage else []),
            "回答只覆盖当前证据，不构成股票涨跌预测、企业评级或投资建议。",
        ]))
        if plan.question.causal_claim_requested:
            all_limitations.append("未提供支持因果关系的直接证据时，不生成因果结论。")
        return ResearchResponse(
            status=status,
            data=answer,
            company=profile,
            evidence=self.registry.list(),
            errors=errors,
            limitations=list(dict.fromkeys(all_limitations)),
            trace_id=trace_id,
            claims=claims,
            tool_trace=tool_trace,
            source_coverage=coverage,
        )

    def _direct_answer(
        self,
        plan: EvidencePlan,
        profile: CompanyProfile | None,
        facts: list[AtomicClaim],
        statements: list[AtomicClaim],
        inferences: list[AtomicClaim],
        conflicts: list[AtomicClaim],
        unknowns: list[AtomicClaim],
    ) -> str:
        if plan.question.missing_inputs:
            return "需要补充输入：" + "；".join(plan.question.missing_inputs)
        if profile is None:
            return "未能在 EFDW 确认企业，未生成研究回答。"
        if conflicts:
            citations = self.registry.cite(*[
                evidence_id for claim in conflicts for evidence_id in claim.evidence_ids
            ])
            return "不同来源的数值存在冲突，不能判定一致；请同时核查原始报告期、单位和精度。" + citations
        if plan.question.question_type.value == "source_comparison":
            if not facts or not statements:
                return "缺少 EFDW 对照值或可比较的原始来源数值，无法判断是否一致。"
            precision = any("精度或舍入不同" in limitation for claim in statements for limitation in claim.limitations)
            citations = self.registry.cite(*[
                evidence_id for claim in [*facts, *statements] for evidence_id in claim.evidence_ids
            ])
            if precision:
                return "数值在各自披露精度下相容，但精度不完全相同；不能据此认定全部陈述一致或已经独立验证。" + citations
            return "当前核对的数值一致；这仅表示来源陈述一致，不构成独立事实验证。" + citations
        if plan.question.causal_claim_requested:
            return "现有材料不能证明该公司特定市场份额或经营结论，更不能据此建立因果关系。缺失证据见 unknown。"
        if plan.question.question_type.value == "company_event":
            return "当前材料不足以判断企业事件或监管风险；未录入监管信息不等于无风险。"
        if plan.question.question_type.value == "methodology":
            if statements:
                return "以下为 MinerU 实际检索到的研究方法片段；未调用生成模型，也不作为企业事实。"
            return "当前学术索引没有提供可核对的方法片段，未调用生成模型补充。"
        lines = []
        for claim in facts:
            label = METRIC_LABELS.get(claim.predicate, claim.predicate)
            lines.append(
                f"{profile.company_name} {claim.period} 年{label}：{claim.value} {claim.unit or ''}。"
                + self.registry.cite(*claim.evidence_ids)
            )
        for claim in inferences:
            label = METRIC_LABELS.get(claim.predicate, claim.predicate)
            lines.append(
                f"{profile.company_name} {claim.period} 的{label}差值：{claim.value} {claim.unit or ''}"
                "（确定性计算，不构成因果关系）。"
                + self.registry.cite(*claim.evidence_ids)
            )
        if lines:
            return "\n".join(lines)
        if statements:
            return "已保留可核对的来源陈述；这些陈述不代表事实已经独立验证。详见 source_statements。"
        if unknowns:
            return "当前证据不足，未进行无依据推断；所需补充材料见 unknowns。"
        return "没有可回答的有效证据。"

    @staticmethod
    def _status(
        plan,
        profile,
        facts,
        statements,
        inferences,
        conflicts,
        unknowns,
        errors,
    ) -> DataStatus:
        if plan.question.missing_inputs:
            return DataStatus.needs_input
        if profile is None:
            return DataStatus.error if errors else DataStatus.missing
        supported = bool(facts or statements or inferences)
        if conflicts:
            return DataStatus.partial
        if not supported:
            return DataStatus.error if errors and not unknowns else DataStatus.missing
        if unknowns or errors:
            return DataStatus.partial
        if any("精度或舍入不同" in limitation for claim in statements for limitation in claim.limitations):
            return DataStatus.partial
        return DataStatus.available

    @staticmethod
    def _as_unknown(claim: AtomicClaim) -> AtomicClaim:
        return claim.model_copy(update={
            "claim_type": ClaimType.unknown,
            "support_status": SupportStatus.unsupported,
            "value": None,
            "unit": None,
            "rule_id": None,
            "quote_start": None,
            "quote_end": None,
            "comparison_value": None,
            "comparison_unit": None,
        })

    def _validate_citations(self, direct_answer: str, claims: list[AtomicClaim]) -> None:
        for evidence_id in CITATION_PATTERN.findall(direct_answer):
            self.registry.require(evidence_id)
        for claim in claims:
            for evidence_id in claim.evidence_ids:
                self.registry.require(evidence_id)

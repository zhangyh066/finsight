import re
from dataclasses import dataclass

from app.finsight.evidence import analysis_evidence, article_evidence
from app.finsight.models import AnalysisResult, CompanyNewsItem, CompanyWatchItem
from app.schemas import AtomicClaim, ClaimType, EvidenceItem
from app.services.claim_validation import ClaimValidator
from app.services.evidence_registry import EvidenceRegistry


POSITIVE_TERMS = (
    "增长", "提升", "回购", "突破", "获批", "备案", "增持", "盈利", "领先", "合作",
    "投资", "中标", "创新高", "改善", "扩产", "签约", "净流入", "纳入",
)
PRESSURE_TERMS = (
    "下滑", "下降", "风险", "处罚", "亏损", "减持", "低于", "压力", "腰斩", "调查",
    "诉讼", "违规", "净卖出", "问询", "违约", "处罚", "跌", "下滑",
)


@dataclass
class ClaimLedger:
    claims: list[AtomicClaim]
    evidence: list[EvidenceItem]
    perspectives: dict[str, str]
    decisions: dict[str, str | None]


class FinSightClaimBuilder:
    def __init__(
        self,
        company: CompanyWatchItem,
        registry: EvidenceRegistry,
        analyses: dict[str, list[AnalysisResult]],
    ):
        self.company = company
        self.registry = registry
        self.analyses = analyses
        self.validator = ClaimValidator(registry)

    @staticmethod
    def _segments(text: str) -> list[str]:
        return [
            match.group(0).strip()
            for match in re.finditer(r"[^。；\n]+[。；]?", text)
            if match.group(0).strip()
        ]

    @staticmethod
    def _best_segment(text: str, terms: tuple[str, ...]) -> str | None:
        candidates = FinSightClaimBuilder._segments(text)
        scored = []
        for candidate in candidates:
            score = sum(candidate.count(term) for term in terms)
            if score:
                scored.append((score, -len(candidate), candidate))
        if scored:
            return max(scored, key=lambda item: (item[0], item[1]))[2]
        return None

    def _perspective(self, text: str, emotion: AnalysisResult | None) -> tuple[str, str]:
        pressure_segment = self._best_segment(text, PRESSURE_TERMS)
        answer = emotion.answer if emotion and emotion.status == "completed" else None
        decision = emotion.decision if emotion else None
        if decision == "abstain":
            return "background", "FinCUGE 对情绪任务拒答，保留为中性背景。"
        if answer == "消极":
            return "pressure", "FinCUGE 将文本判为消极；只用于来源压力表述分栏。"
        if answer == "积极" and pressure_segment is None:
            return "positive", "FinCUGE 将文本判为积极；只用于来源积极表述分栏。"
        if pressure_segment is not None:
            return "pressure", "原文命中压力或风险词；词语定位不代表风险已经成立。"
        if answer == "积极":
            return "positive", "FinCUGE 将文本判为积极；只用于来源积极表述分栏。"
        return "background", "情绪为中性、缺失或需要保留背景，未强行归入积极或压力。"

    def build(self, items: list[CompanyNewsItem]) -> ClaimLedger:
        claims = []
        evidence = []
        perspectives = {}
        decisions = {}
        for item in items:
            record = item.news
            if not record.content:
                continue
            article = article_evidence(self.company, item)
            self.registry.register(article)
            evidence.append(article)
            emotion = next(
                (result for result in self.analyses.get(record.news_id, []) if result.task == "emotion"),
                None,
            )
            if emotion is not None:
                model_item = analysis_evidence(self.company, item, emotion)
                self.registry.register(model_item)
                evidence.append(model_item)
            text = article.text
            perspective, reason = self._perspective(text, emotion)
            terms = PRESSURE_TERMS if perspective == "pressure" else POSITIVE_TERMS
            excerpt = self._best_segment(text, terms) if perspective != "background" else None
            excerpt = excerpt or record.title
            start = text.index(excerpt)
            claim = self.registry.create_claim(
                claim_type=ClaimType.source_statement,
                subject=self.company.display_name,
                company_id=self.company.company_id,
                predicate=f"{perspective}_source_expression",
                value=excerpt,
                evidence_ids=[article.evidence_id],
                quote_start=start,
                quote_end=start + len(excerpt),
                limitations=[reason, "该分栏不证明企业实际经营改善、恶化或股票走势。"],
            )
            claim = self.validator.validate(claim)
            claims.append(claim)
            perspectives[claim.claim_id] = perspective
            decisions[claim.claim_id] = emotion.decision if emotion else None
        return ClaimLedger(claims, evidence, perspectives, decisions)

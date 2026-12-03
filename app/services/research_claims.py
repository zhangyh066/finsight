import re
from decimal import Decimal

from app.schemas import (
    AtomicClaim,
    ClaimType,
    CompanyProfile,
    EvidenceItem,
    EvidencePlan,
    QuestionType,
    SourceType,
)
from app.services.evidence_registry import EvidenceRegistry
from app.services.question_parser import DEFAULT_FINANCIAL_METRICS, METRIC_ALIASES


class ResearchClaimBuilder:
    def __init__(self, registry: EvidenceRegistry, profile: CompanyProfile):
        self.registry = registry
        self.profile = profile

    def build(self, plan: EvidencePlan) -> list[AtomicClaim]:
        question_type = plan.question.question_type
        if question_type == QuestionType.financial_trend:
            return self._financial(plan)
        if question_type == QuestionType.source_comparison:
            return self._source_comparison(plan)
        if question_type == QuestionType.company_event:
            return self._company_event(plan)
        if question_type == QuestionType.industry_analysis:
            return self._industry(plan)
        if question_type == QuestionType.methodology:
            return self._methodology(plan)
        if question_type == QuestionType.comprehensive:
            financial = self._financial(plan)
            industry = self._industry(plan)
            risk = self._unknown(
                "风险与监管覆盖",
                "综合研究仍需单独核查监管、司法和负面材料，当前不推断无风险。",
                ["监管与司法材料", "负面及风险事件材料"],
            )
            return [*financial, *industry, risk]
        return [self._unknown("问题类型", "无法确定研究问题类型。", ["明确的问题类型"])]

    def _financial(self, plan: EvidencePlan) -> list[AtomicClaim]:
        metrics = plan.question.metrics or DEFAULT_FINANCIAL_METRICS
        financial = self._financial_items()
        claims = []
        for metric in metrics:
            items = [item for item in financial if item.evidence_id.rsplit(":", 1)[-1] == metric]
            if not items:
                claims.append(self._unknown(
                    metric,
                    "EFDW 缺少所需指标或期间。",
                    [f"EFDW {metric} 对应期间原始值"],
                ))
                continue
            latest = max(items, key=lambda item: int(item.period))
            claims.append(self.registry.create_claim(
                claim_type=ClaimType.fact,
                subject=self.profile.company_name,
                company_id=self.profile.company_id,
                predicate=metric,
                value=latest.value,
                unit=latest.unit,
                period=latest.period,
                evidence_ids=[latest.evidence_id],
            ))
            previous_candidates = [item for item in items if int(item.period) < int(latest.period)]
            asks_change = any(marker in plan.question.question for marker in ["变化", "增长", "下降", "趋势", "如何"])
            if asks_change:
                if not previous_candidates:
                    claims.append(self._unknown(
                        f"{metric} 年度变化",
                        "缺少上一年度 EFDW 原值，不能计算变化。",
                        [f"EFDW {metric} 上一年度值"],
                    ))
                    continue
                previous = max(previous_candidates, key=lambda item: int(item.period))
                delta = Decimal(str(latest.value)) - Decimal(str(previous.value))
                claims.append(self.registry.create_claim(
                    claim_type=ClaimType.inference,
                    subject=self.profile.company_name,
                    company_id=self.profile.company_id,
                    predicate=metric,
                    value=self._decimal_text(delta),
                    unit=latest.unit,
                    period=f"{previous.period}->{latest.period}",
                    evidence_ids=[previous.evidence_id, latest.evidence_id],
                    rule_id="year_over_year_delta",
                ))
        return claims

    def _source_comparison(self, plan: EvidencePlan) -> list[AtomicClaim]:
        if not plan.question.metrics:
            return [self._unknown(
                "来源比较指标",
                "请明确需要比较的财务指标或事件，当前不执行泛泛的一致性判断。",
                ["需要比较的指标或事件"],
            )]
        claims = []
        for metric in plan.question.metrics:
            financial = [
                item for item in self._financial_items()
                if item.evidence_id.rsplit(":", 1)[-1] == metric
            ]
            target_year = plan.question.period_start
            if financial:
                latest = max(financial, key=lambda item: int(item.period))
                target_year = target_year or int(latest.period)
                claims.append(self.registry.create_claim(
                    claim_type=ClaimType.fact,
                    subject=self.profile.company_name,
                    company_id=self.profile.company_id,
                    predicate=metric,
                    value=latest.value,
                    unit=latest.unit,
                    period=latest.period,
                    evidence_ids=[latest.evidence_id],
                ))
            else:
                claims.append(self._unknown(
                    metric,
                    "缺少 EFDW 对照指标。",
                    [f"EFDW {metric} 原始值"],
                ))
            source_count = 0
            for item in self._material_items():
                claim = self._comparison_statement(item, metric, target_year)
                if claim:
                    claims.append(claim)
                    source_count += 1
            if source_count == 0:
                claims.append(self._unknown(
                    f"{metric} 来源比较",
                    "没有可比较的原始来源数值，不能判断是否一致。",
                    ["包含目标指标、期间和单位的原始材料"],
                ))
        return claims

    def _comparison_statement(
        self,
        item: EvidenceItem,
        metric: str,
        target_year: int | None,
    ) -> AtomicClaim | None:
        aliases = METRIC_ALIASES[metric]
        ranked_segments = []
        for raw, start in self._segments(item.text):
            matching_ranks = [rank for rank, alias in enumerate(aliases) if alias in raw]
            if matching_ranks:
                ranked_segments.append((min(matching_ranks), raw, start))
        if not ranked_segments:
            return None
        best_rank = min(item[0] for item in ranked_segments)
        for _, raw, start in (item for item in ranked_segments if item[0] == best_rank):
            default_unit = self._default_unit(item.text)
            year_matches = list(re.finditer(
                r"(20\d{2})年\s*(?:为|达到|达|：|:)?\s*(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|千元|元|%|％)?",
                raw,
            ))
            selected = None
            for match in year_matches:
                if target_year is None or int(match.group(1)) == target_year:
                    selected = (match.group(2), match.group(3) or default_unit)
                    break
            if selected is None:
                explicit = re.search(
                    r"(\d[\d,]*(?:\.\d+)?)\s*(亿元|万元|千元|元|%|％)",
                    raw,
                )
                if explicit:
                    selected = (explicit.group(1), explicit.group(2))
            if selected is None or not selected[1]:
                continue
            if target_year is not None:
                metadata = item.value if isinstance(item.value, dict) else {}
                reporting_period = metadata.get("reporting_period") or ""
                if (
                    str(target_year) not in raw
                    and "去年" not in raw
                    and str(target_year) not in reporting_period
                ):
                    continue
            leading = len(raw) - len(raw.lstrip())
            quote = raw.strip()
            quote_start = start + leading
            return self.registry.create_claim(
                claim_type=ClaimType.source_statement,
                subject=self.profile.company_name,
                company_id=self.profile.company_id,
                predicate=metric,
                value=quote,
                period=str(target_year) if target_year else None,
                evidence_ids=[item.evidence_id],
                quote_start=quote_start,
                quote_end=quote_start + len(quote),
                comparison_value=selected[0],
                comparison_unit=selected[1],
            )
        return None

    def _company_event(self, plan: EvidencePlan) -> list[AtomicClaim]:
        materials = self._material_items()
        if not materials:
            sources = list(dict.fromkeys(
                source_type.value
                for requirement in plan.requirements
                for source_type in requirement.source_types
            ))
            return [self._unknown(
                "企业事件与风险",
                "当前材料库没有符合问题要求的材料，不能作出无风险或事件存在的判断。",
                [f"{source} 原始材料" for source in sources] or ["企业事件原始材料"],
            )]
        claims = []
        for item in materials:
            excerpt = self._best_excerpt(item.text, ["处罚", "诉讼", "监管", "风险", "违规", "调查"])
            if excerpt and any(marker in excerpt for marker in ["处罚", "诉讼", "监管", "风险", "违规", "调查"]):
                claims.append(self._statement_from_excerpt(item, excerpt, "企业事件与风险"))
        if not claims:
            claims.append(self._unknown(
                "企业事件与风险",
                "现有材料未提供可确认的风险事件；这不等于无风险，也不代表监管和司法覆盖完整。",
                ["监管、司法及负面事件材料"],
            ))
        return claims

    def _industry(self, plan: EvidencePlan) -> list[AtomicClaim]:
        materials = [
            item for item in self._material_items()
            if isinstance(item.value, dict)
            and item.value.get("source_type") == SourceType.industry_source.value
        ]
        claims = []
        for item in materials:
            excerpt = self._best_excerpt(
                item.text,
                ["装车量", "产量", "销量", "出口", "市场份额", "竞争", "产能", "供需", "政策"],
            )
            if excerpt:
                claims.append(self._statement_from_excerpt(item, excerpt, "行业与竞争材料"))
        if not claims:
            claims.append(self._unknown(
                "行业与竞争环境",
                "缺少可使用的行业来源材料。",
                ["行业协会或研究机构原始材料"],
            ))
        if plan.question.causal_claim_requested:
            claims.append(self._unknown(
                "行业与公司特定结论的因果关系",
                "行业总量或趋势不能单独证明该公司市场份额、经营改善或因果关系。",
                ["公司同期可比指标", "直接公司披露", "支持因果关系的直接证据"],
            ))
        return claims

    def _methodology(self, plan: EvidencePlan) -> list[AtomicClaim]:
        documents = [
            item for item in self.registry.list() if item.kind == "research_reference"
        ]
        if not documents:
            return [self._unknown(
                "研究方法",
                "MinerU 当前索引没有返回可用文献片段。",
                ["相关金融概念或方法的学术文献"],
            )]
        claims = []
        keywords = [
            alias
            for metric in plan.question.metrics
            for alias in METRIC_ALIASES.get(metric, [])
        ] + ["计算", "公式", "方法", "定义", "指标"]
        for item in documents:
            excerpt = self._best_excerpt(item.text, keywords)
            if excerpt:
                claims.append(self._statement_from_excerpt(item, excerpt, "研究方法参考"))
        if not claims:
            claims.append(self._unknown(
                "研究方法",
                "检索结果没有可核对的方法片段，未调用生成模型补充。",
                ["包含目标指标定义或公式的文献"],
            ))
        return claims

    def _statement_from_excerpt(
        self,
        item: EvidenceItem,
        excerpt: str,
        predicate: str,
    ) -> AtomicClaim:
        start = item.text.index(excerpt)
        return self.registry.create_claim(
            claim_type=ClaimType.source_statement,
            subject=self.profile.company_name,
            company_id=self.profile.company_id,
            predicate=predicate,
            value=excerpt,
            evidence_ids=[item.evidence_id],
            quote_start=start,
            quote_end=start + len(excerpt),
        )

    @staticmethod
    def _decimal_text(value: Decimal) -> str:
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text

    def _unknown(self, predicate: str, reason: str, missing: list[str]) -> AtomicClaim:
        return self.registry.create_unknown(
            subject=self.profile.company_name,
            company_id=self.profile.company_id,
            predicate=predicate,
            reason=reason,
            missing_materials=missing,
        )

    def _financial_items(self) -> list[EvidenceItem]:
        return [item for item in self.registry.list() if item.kind == "financial_metric"]

    def _material_items(self) -> list[EvidenceItem]:
        return [item for item in self.registry.list() if item.kind == "news_article"]

    @staticmethod
    def _segments(text: str) -> list[tuple[str, int]]:
        return [
            (match.group(0), match.start())
            for match in re.finditer(r"[^。；\n]+[。；]?", text)
            if match.group(0).strip()
        ]

    @staticmethod
    def _default_unit(text: str) -> str | None:
        match = re.search(r"单位[：:]\s*(千元|万元|亿元|元)", text)
        return match.group(1) if match else None

    def _best_excerpt(self, text: str, keywords: list[str]) -> str | None:
        candidates = self._segments(text)
        scored = []
        for raw, _ in candidates:
            score = sum(raw.count(keyword) for keyword in keywords)
            if score:
                scored.append((score, len(raw), raw.strip()))
        if not scored:
            return None
        return max(scored, key=lambda item: (item[0], item[1]))[2]

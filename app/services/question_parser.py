import re

from app.schemas import (
    EvidencePlan,
    EvidenceRequirement,
    QuestionType,
    ResearchQuestion,
    SourceType,
)


METRIC_ALIASES = {
    "revenue": ["营业收入", "营收", "收入"],
    "net_income": ["归母净利润", "净利润"],
    "roe": ["净资产收益率", "roe"],
    "roa": ["总资产收益率", "roa"],
    "gross_margin": ["毛利率"],
    "leverage": ["资产负债率", "杠杆率"],
    "current_ratio": ["流动比率"],
    "ocf": ["经营活动现金流", "经营现金流", "现金流"],
}
DEFAULT_FINANCIAL_METRICS = [
    "revenue", "net_income", "roe", "roa", "gross_margin", "leverage", "current_ratio", "ocf"
]


class ResearchQuestionParser:
    def parse(
        self,
        question: str,
        company_query: str | None = None,
        period_start: int | None = None,
        period_end: int | None = None,
        source_types: list[SourceType] | None = None,
    ) -> EvidencePlan:
        question = question.strip()
        normalized = question.casefold()
        rules = []
        metrics = []
        for metric, aliases in METRIC_ALIASES.items():
            if any(alias.casefold() in normalized for alias in aliases):
                metrics.append(metric)
                rules.append(f"metric_alias:{metric}")

        missing = []
        company, company_errors = self._company(question, company_query)
        missing.extend(company_errors)
        if company:
            rules.append("company_query_resolved")
        period_start, period_end, period_errors = self._period(
            question, period_start, period_end
        )
        missing.extend(period_errors)
        if period_start:
            rules.append("period_explicit")

        question_type = self._question_type(normalized, metrics)
        rules.append(f"question_type:{question_type.value}")
        causal = any(marker in normalized for marker in ["证明", "导致", "因果", "因此", "是否说明"])
        if causal:
            rules.append("causal_language_detected")
        if question_type == QuestionType.unknown:
            missing.append("问题类型无法确定，请明确财务、事件、行业、来源核对或方法论问题")

        requirements = self._requirements(
            question_type,
            normalized,
            metrics,
            period_start,
            period_end,
            source_types,
        )
        effective_source_types = list(dict.fromkeys(
            source_type
            for requirement in requirements
            for source_type in requirement.source_types
        ))
        parsed = ResearchQuestion(
            question=question,
            company_query=company,
            question_type=question_type,
            metrics=metrics,
            period_start=period_start,
            period_end=period_end,
            source_types=effective_source_types,
            causal_claim_requested=causal,
            missing_inputs=list(dict.fromkeys(missing)),
            parser_rules=list(dict.fromkeys(rules)),
        )
        required_tools = [
            tool for tool in ("EFDW", "SQLite", "MinerU")
            if any(requirement.source == tool for requirement in requirements)
        ]
        return EvidencePlan(
            question=parsed,
            requirements=requirements,
            required_tools=required_tools,
            max_supplemental_rounds=1,
        )

    @staticmethod
    def _company(question: str, company_query: str | None) -> tuple[str | None, list[str]]:
        codes = list(dict.fromkeys(re.findall(r"(?<!\d)(\d{6})(?!\d)", question)))
        query = company_query.strip() if company_query and company_query.strip() else None
        errors = []
        if len(codes) > 1:
            errors.append("问题包含多个股票代码，请明确目标企业")
        query_codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", query or "")
        if codes and query_codes and codes[0] != query_codes[0]:
            errors.append("问题中的股票代码与 company_query 不一致")
        company = codes[0] if len(codes) == 1 else query
        if not company:
            errors.append("缺少企业名称或六位股票代码")
        return company, errors

    @staticmethod
    def _period(
        question: str,
        period_start: int | None,
        period_end: int | None,
    ) -> tuple[int | None, int | None, list[str]]:
        errors = []
        years = [int(year) for year in re.findall(r"(20\d{2})\s*年", question)]
        if period_start is None and period_end is None and years:
            period_start = min(years)
            period_end = max(years)
        elif period_start is None or period_end is None:
            if period_start != period_end:
                errors.append("period_start 和 period_end 必须同时提供")
        if period_start is not None and period_end is not None and period_start > period_end:
            errors.append("起始年份不能晚于结束年份")
        return period_start, period_end, errors

    @staticmethod
    def _question_type(question: str, metrics: list[str]) -> QuestionType:
        source_markers = ["来源", "媒体", "财联社", "官网", "公告", "年报", "报道"]
        comparison_markers = ["一致", "不一致", "差异", "矛盾", "对比", "核对", "相比"]
        if any(marker in question for marker in comparison_markers) and any(
            marker in question for marker in source_markers
        ):
            return QuestionType.source_comparison
        if any(marker in question for marker in ["研究方法", "方法论", "如何计算", "什么是", "概念", "文献"]):
            return QuestionType.methodology
        if any(marker in question for marker in ["综合", "全面", "研究报告", "企业研究"]):
            return QuestionType.comprehensive
        if any(marker in question for marker in ["行业", "竞争", "市场份额", "装车量", "供需", "产能", "政策"]):
            return QuestionType.industry_analysis
        if any(marker in question for marker in ["新闻", "处罚", "诉讼", "监管", "风险", "事件", "近期发生"]):
            return QuestionType.company_event
        if metrics or any(marker in question for marker in ["财务", "业绩", "经营情况", "年报", "利润"]):
            return QuestionType.financial_trend
        return QuestionType.unknown

    def _requirements(
        self,
        question_type: QuestionType,
        question: str,
        metrics: list[str],
        period_start: int | None,
        period_end: int | None,
        source_types: list[SourceType] | None,
    ) -> list[EvidenceRequirement]:
        if question_type == QuestionType.unknown:
            return []

        def requirement(
            source: str,
            kind: str,
            required: bool,
            purpose: str,
            min_items: int = 1,
            use_metrics: bool = False,
            use_period: bool = False,
            effective_sources: list[SourceType] | None = None,
        ) -> EvidenceRequirement:
            return EvidenceRequirement(
                requirement_id=f"req:{source.lower()}:{kind}",
                source=source,
                evidence_kind=kind,
                required=required,
                purpose=purpose,
                min_items=min_items,
                metrics=metrics if use_metrics else [],
                period_start=period_start if use_period else None,
                period_end=period_end if use_period else None,
                source_types=effective_sources or [],
            )

        requirements = [
            requirement("EFDW", "company_profile", True, "确认企业身份与基本资料"),
            requirement("SQLite", "source_coverage", True, "评估样本、来源和证据覆盖边界"),
        ]
        financial_metrics = metrics or DEFAULT_FINANCIAL_METRICS
        if question_type in {QuestionType.financial_trend, QuestionType.comprehensive}:
            requirements.append(requirement(
                "EFDW", "financial_metric", True, "回答财务指标及历史变化", use_period=True
            ).model_copy(update={"metrics": financial_metrics}))
        if question_type in {QuestionType.financial_trend, QuestionType.comprehensive}:
            requirements.append(requirement(
                "SQLite", "news_article", True, "补充企业披露和来源陈述", use_period=True,
                effective_sources=source_types,
            ))
        if question_type == QuestionType.comprehensive:
            requirements.append(requirement(
                "MinerU", "research_reference", False, "补充研究方法与学术参考，不作为企业事实"
            ))
        if question_type == QuestionType.company_event:
            effective = source_types
            if effective is None:
                if any(marker in question for marker in ["监管", "处罚"]):
                    effective = [SourceType.regulator, SourceType.exchange_disclosure]
                elif any(marker in question for marker in ["诉讼", "司法"]):
                    effective = [SourceType.judicial]
                elif "风险" in question:
                    effective = [
                        SourceType.company_official,
                        SourceType.exchange_disclosure,
                        SourceType.regulator,
                        SourceType.financial_media,
                        SourceType.judicial,
                    ]
            requirements.append(requirement(
                "SQLite", "news_article", True, "查询企业事件与风险材料", use_period=True,
                effective_sources=effective,
            ))
            requirements.append(requirement(
                "SQLite", "news_analysis", False, "读取已保存的文本分析，不作为事实证明"
            ))
        if question_type == QuestionType.industry_analysis:
            requirements.append(requirement(
                "SQLite", "news_article", True, "查询行业与竞争材料", use_period=True,
                effective_sources=source_types or [SourceType.industry_source],
            ))
            requirements.append(requirement(
                "MinerU", "research_reference", False, "学术研究方法背景，不作为近期行业证据"
            ))
        if question_type == QuestionType.source_comparison:
            requirements.append(requirement(
                "SQLite", "news_article", True, "比较不同来源的原始陈述", min_items=2,
                use_period=True, effective_sources=source_types,
            ))
            requirements.append(requirement(
                "SQLite", "news_analysis", False, "保留各来源文本分析边界"
            ))
            if metrics:
                requirements.append(requirement(
                    "EFDW", "financial_metric", True, "以 EFDW 核对财务数字", use_period=True, use_metrics=True
                ))
        if question_type == QuestionType.methodology:
            requirements.append(requirement(
                "MinerU", "research_reference", True, "检索金融概念和研究方法"
            ))
            if metrics:
                requirements.append(requirement(
                    "EFDW", "financial_metric", False, "提供实际指标上下文", use_period=True, use_metrics=True
                ))
        return requirements

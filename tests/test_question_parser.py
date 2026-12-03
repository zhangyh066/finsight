from app.schemas import QuestionType, SourceType
from app.services.question_parser import ResearchQuestionParser


PARSER = ResearchQuestionParser()


def requirement(plan, source, kind):
    return next(item for item in plan.requirements if item.source == source and item.evidence_kind == kind)


def test_financial_question_builds_metric_period_and_coverage_requirements():
    plan = PARSER.parse(
        "宁德时代2025年营收和净利润如何变化？",
        company_query="300750",
    )

    assert plan.question.question_type == QuestionType.financial_trend
    assert plan.question.company_query == "300750"
    assert plan.question.metrics == ["revenue", "net_income"]
    assert plan.question.period_start == 2025
    assert plan.question.period_end == 2025
    assert plan.question.missing_inputs == []
    financial = requirement(plan, "EFDW", "financial_metric")
    assert financial.required is True
    assert financial.metrics == ["revenue", "net_income"]
    assert financial.period_start == 2025
    assert requirement(plan, "SQLite", "source_coverage").required is True
    assert plan.required_tools == ["EFDW", "SQLite"]
    assert plan.max_supplemental_rounds == 1


def test_code_and_year_range_are_extracted_from_question():
    plan = PARSER.parse("300750 在 2024年—2025年 的 ROE 与毛利率如何变化")

    assert plan.question.company_query == "300750"
    assert plan.question.metrics == ["roe", "gross_margin"]
    assert plan.question.period_start == 2024
    assert plan.question.period_end == 2025
    assert plan.question.missing_inputs == []


def test_source_comparison_requires_two_materials_and_efdw_for_metrics():
    plan = PARSER.parse(
        "财联社与公司年报的营收数字是否完全一致？",
        company_query="300750",
    )

    assert plan.question.question_type == QuestionType.source_comparison
    materials = requirement(plan, "SQLite", "news_article")
    assert materials.min_items == 2
    assert materials.required is True
    assert requirement(plan, "EFDW", "financial_metric").metrics == ["revenue"]
    assert requirement(plan, "SQLite", "news_analysis").required is False


def test_industry_causal_question_preserves_causal_boundary():
    plan = PARSER.parse(
        "行业装车量增长是否证明宁德时代市场份额提升？",
        company_query="300750",
    )

    assert plan.question.question_type == QuestionType.industry_analysis
    assert plan.question.causal_claim_requested is True
    assert "causal_language_detected" in plan.question.parser_rules
    assert requirement(plan, "SQLite", "news_article").source_types == [SourceType.industry_source]
    assert requirement(plan, "MinerU", "research_reference").required is False


def test_regulator_question_requests_regulatory_and_disclosure_materials():
    plan = PARSER.parse(
        "宁德时代近期是否存在监管风险？",
        company_query="300750",
    )

    assert plan.question.question_type == QuestionType.company_event
    sources = requirement(plan, "SQLite", "news_article").source_types
    assert sources == [SourceType.regulator, SourceType.exchange_disclosure]
    assert plan.question.causal_claim_requested is False


def test_methodology_question_uses_mineru_without_inventing_financial_values():
    plan = PARSER.parse("ROE 如何计算？", company_query="300750")

    assert plan.question.question_type == QuestionType.methodology
    assert plan.question.metrics == ["roe"]
    assert requirement(plan, "MinerU", "research_reference").required is True
    assert requirement(plan, "EFDW", "financial_metric").required is False


def test_missing_company_unknown_question_and_conflicting_inputs_are_visible():
    missing_company = PARSER.parse("2025年营收如何变化")
    unknown = PARSER.parse("今天天气怎么样", company_query="300750")
    conflicting = PARSER.parse("300750 和 600519 的 2025年营收对比")

    assert any("缺少企业" in item for item in missing_company.question.missing_inputs)
    assert any("问题类型" in item for item in unknown.question.missing_inputs)
    assert any("多个股票代码" in item for item in conflicting.question.missing_inputs)
    assert PARSER.parse(
        "300750 的营收变化",
        period_start=2025,
        period_end=2024,
    ).question.missing_inputs == ["起始年份不能晚于结束年份"]


def test_explicit_source_filter_is_not_broadened_and_comprehensive_uses_all_tools():
    filtered = PARSER.parse(
        "宁德时代近期风险如何？",
        company_query="300750",
        source_types=[SourceType.financial_media],
    )
    comprehensive = PARSER.parse("请生成300750的综合研究报告")

    assert filtered.question.source_types == [SourceType.financial_media]
    assert comprehensive.question.question_type == QuestionType.comprehensive
    assert comprehensive.required_tools == ["EFDW", "SQLite", "MinerU"]
    assert requirement(comprehensive, "MinerU", "research_reference").required is False

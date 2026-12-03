import hashlib
from datetime import datetime, timezone
from types import SimpleNamespace

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.research_agent import ResearchAgent
from app.schemas import (
    ContentRights,
    ContentScope,
    FinCUGEResult,
    NewsAnalysis,
    NewsArticle,
    NewsRecord,
    ResearchAskRequest,
    SourceIndependence,
    SourceType,
    VerificationStatus,
)
from app.services.company_resolver import CompanyResolver
from app.services.coverage import SourceCoverageService
from app.services.news import NewsService


RAW_COMPANY = {
    "stkcd": "300750",
    "company_name": "宁德时代",
    "industry_code": "C",
    "industry_category": "制造业",
    "list_date": "2018-06-11",
    "panel": [
        {
            "year": 2024,
            "revenue": 362012554000.0,
            "net_income": 50744682000.0,
            "roe": 0.1855678782370443,
            "roa": 0.06450665227542562,
            "gross_margin": 0.2444489673692366,
            "leverage": 0.6523824441586552,
            "current_ratio": 1.6084106999337462,
            "ocf": 96990345000.0,
        },
        {
            "year": 2025,
            "revenue": 423701834000.0,
            "net_income": 72201282000.0,
            "roe": 0.1945988123473417,
            "roa": 0.07406569751172316,
            "gross_margin": 0.26272847570445024,
            "leverage": 0.619392859502542,
            "current_ratio": 1.5976977528298284,
            "ocf": 133219982000.0,
        },
    ],
}


class FakeEFDW:
    def get_company(self, stock_code):
        return RAW_COMPANY

    def resolve_name(self, name):
        return {
            "raw_name": name,
            "stkcd": "300750",
            "match_type": "Current Exact Match",
            "score": 1.0,
        }


class EmptyDocuments:
    def __init__(self):
        self.queries = []

    def search(self, query, top_k, company_id=None):
        self.queries.append(query)
        return []


def make_record(news_id, source_type, title, text, url):
    article = NewsArticle(
        news_id=news_id,
        company_id="cn_share:300750",
        stock_code="300750",
        company_name="宁德时代",
        title=title,
        text=text,
        source=title,
        source_type=source_type,
        source_group_id=f"source_group:{source_type.value}",
        source_independence=SourceIndependence.primary,
        verification_status=VerificationStatus.original_checked,
        verification_notes="核对真实公开材料，仅保存必要片段",
        access_basis="official_public",
        content_rights=ContentRights.excerpt_only,
        content_scope=ContentScope.excerpt,
        source_locator=url,
        published_at=datetime(2026, 3, 10, tzinfo=timezone.utc),
        url=url,
        document_type="annual_report" if source_type == SourceType.company_official else "industry_monthly_statistics",
        reporting_period="2025年度",
    )

    def result(task):
        return FinCUGEResult(
            task=task,
            answer="测试记录",
            decision="hint",
            decision_reason="stored_output",
            request_id=f"{news_id}-{task}",
            raw_response={"request_id": f"{news_id}-{task}"},
        )

    return NewsRecord(
        article=article,
        analysis=NewsAnalysis(
            analysis_id=f"analysis-{news_id}",
            news_id=news_id,
            company_id=article.company_id,
            emotion=result("emotion"),
            news_category=result("newscat"),
            entity=result("entity"),
            source_locator="stored FinCUGE output",
        ),
    )


def official_pdf():
    return make_record(
        "4d491dc929d439dd7c4bebcd",
        SourceType.company_official,
        "宁德时代官方年度报告",
        "报告期：2025年1月1日至2025年12月31日。\n五、主要会计数据和财务指标（单位：千元）：\n营业收入：2025年423,701,834；2024年362,012,554；本年比上年增减17.04%。",
        "https://www.catl.com/uploads/1/file/public/202603/20260310105829_c5p2l3q9ll.pdf",
    )


def cls_media():
    record = make_record(
        "23098980f0a0ce385fdc3835",
        SourceType.financial_media,
        "财联社财报解读",
        "财务数据显示，公司去年实现营业收入4237亿元，同比增长17%；归属于上市公司股东的净利润722亿元，同比增长42%。",
        "https://www.cls.cn/detail/2307672",
    )
    record.article = record.article.model_copy(update={"source_independence": SourceIndependence.independent_reporting})
    return record


def cabia_industry():
    return make_record(
        "cd722d7be5cac776a3157b1f",
        SourceType.industry_source,
        "电池联盟月度数据",
        "1-12月，国内动力电池累计装车量769.7GWh，累计同比增长40.4%。",
        "https://mp.weixin.qq.com/s/FTZo1DEWRm_N5wCD8zLFZA",
    )


def agent_for(records, tmp_path):
    store = SQLiteNewsStore(tmp_path / "db")
    for record in records:
        store.save(record)
    documents = EmptyDocuments()
    agent = ResearchAgent(
        CompanyResolver(FakeEFDW()),
        NewsService(SimpleNamespace(), SimpleNamespace(), store),
        documents,
        SourceCoverageService(store),
    )
    return agent, documents


def test_financial_question_returns_efdw_facts_and_exact_delta(tmp_path):
    agent, _ = agent_for([], tmp_path)
    response = agent.run(ResearchAskRequest(
        question="宁德时代2025年营收和净利润如何变化？",
        company_query="300750",
    ))

    assert response.status.value == "available"
    assert len(response.data.facts) == 2
    assert len(response.data.inferences) == 2
    assert response.data.unknowns == []
    values = {claim.predicate: claim.value for claim in response.data.facts}
    assert values == {"revenue": 423701834000.0, "net_income": 72201282000.0}
    deltas = {claim.predicate: claim.value for claim in response.data.inferences}
    assert deltas == {"revenue": "61689280000", "net_income": "21456600000"}
    assert "423701834000.0 元" in response.data.direct_answer
    assert [trace.tool for trace in response.tool_trace] == [
        "parse_question", "resolve_company", "collect_efdw", "collect_materials",
        "retrieve_documents", "build_claims", "validate_claims", "render_answer",
    ]


def test_source_comparison_preserves_precision_and_does_not_claim_independent_truth(tmp_path):
    agent, _ = agent_for([official_pdf(), cls_media()], tmp_path)
    response = agent.run(ResearchAskRequest(
        question="财联社与公司年报的营收数字是否完全一致？",
        company_query="300750",
    ))

    assert response.status.value == "partial"
    assert "精度不完全相同" in response.data.direct_answer
    assert response.data.conflicts == []
    assert response.data.unknowns == []
    assert response.data.source_statements
    assert any(
        "精度或舍入不同" in limitation
        for claim in response.data.source_statements
        for limitation in claim.limitations
    )


def test_regulator_question_returns_missing_not_no_risk(tmp_path):
    agent, _ = agent_for([official_pdf()], tmp_path)
    response = agent.run(ResearchAskRequest(
        question="宁德时代近期是否存在监管风险？",
        company_query="300750",
    ))

    assert response.status.value == "missing"
    assert response.data.facts == []
    assert response.data.source_statements == []
    assert response.data.unknowns
    assert "不等于无风险" in response.data.direct_answer


def test_industry_causal_question_keeps_evidence_but_rejects_company_causality(tmp_path):
    agent, _ = agent_for([cabia_industry()], tmp_path)
    response = agent.run(ResearchAskRequest(
        question="行业装车量增长是否证明宁德时代市场份额提升？",
        company_query="300750",
    ))

    assert response.status.value == "partial"
    assert "769.7GWh" in response.data.source_statements[0].value
    assert response.data.unknowns
    assert "不能证明" in response.data.direct_answer
    assert "因果关系" in response.data.unknowns[-1].predicate


def test_methodology_empty_index_uses_only_one_supplemental_search(tmp_path):
    agent, documents = agent_for([], tmp_path)
    response = agent.run(ResearchAskRequest(
        question="ROE 如何计算？",
        company_query="300750",
    ))

    assert response.status.value == "missing"
    assert response.data.unknowns
    assert len(documents.queries) == 2
    assert documents.queries[0] == "ROE 如何计算？"
    assert "研究方法" in documents.queries[1]


def test_needs_input_does_not_run_tools_or_invent_company(tmp_path):
    agent, documents = agent_for([], tmp_path)
    response = agent.run(ResearchAskRequest(question="2025年营收如何变化"))

    assert response.status.value == "needs_input"
    assert "缺少企业" in response.data.direct_answer
    assert response.data.facts == []
    assert response.evidence == []
    assert documents.queries == []


def test_all_claim_references_belong_to_registry_and_repeat_is_stable(tmp_path):
    agent, _ = agent_for([official_pdf(), cls_media()], tmp_path)
    request = ResearchAskRequest(
        question="财联社与公司年报的营收数字是否完全一致？",
        company_query="300750",
    )
    first = agent.run(request)
    second = agent.run(request)
    allowed = {item.evidence_id for item in first.evidence}

    assert all(evidence_id in allowed for claim in first.claims for evidence_id in claim.evidence_ids)
    assert first.data.direct_answer == second.data.direct_answer
    assert [claim.claim_id for claim in first.claims] == [claim.claim_id for claim in second.claims]
    assert first.trace_id != second.trace_id


def test_efdw_failure_returns_error_without_replacing_financial_data(tmp_path):
    class FailedEFDW(FakeEFDW):
        def get_company(self, stock_code):
            raise AdapterError("EFDW", "unavailable", "测试 EFDW 中断")

    store = SQLiteNewsStore(tmp_path / "db")
    agent = ResearchAgent(
        CompanyResolver(FailedEFDW()),
        NewsService(SimpleNamespace(), SimpleNamespace(), store),
        EmptyDocuments(),
        SourceCoverageService(store),
    )
    response = agent.run(ResearchAskRequest(
        question="300750 的 2025年营收是多少？",
    ))

    assert response.status.value == "error"
    assert response.data.facts == []
    assert response.errors[0].source == "EFDW"


def test_mineru_failure_degrades_to_missing_without_generated_answer(tmp_path):
    class FailedDocuments:
        def search(self, query, top_k, company_id=None):
            raise AdapterError("MinerU", "search_failed", "测试 MinerU 中断")

    store = SQLiteNewsStore(tmp_path / "db")
    agent = ResearchAgent(
        CompanyResolver(FakeEFDW()),
        NewsService(SimpleNamespace(), SimpleNamespace(), store),
        FailedDocuments(),
        SourceCoverageService(store),
    )
    response = agent.run(ResearchAskRequest(
        question="ROE 如何计算？",
        company_query="300750",
    ))

    assert response.status.value == "missing"
    assert response.data.source_statements == []
    assert response.data.unknowns
    assert response.errors[0].source == "MinerU"
    assert "未调用生成模型补充" in response.data.direct_answer

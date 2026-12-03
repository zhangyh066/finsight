from types import SimpleNamespace

import pytest

from app.adapters.errors import AdapterError
from app.orchestrator import ResearchOrchestrator
from app.schemas import DataStatus, EvidenceItem, RetrievedDocument
from app.services.company_resolver import CompanyResolver
from app.services.validation import validate_evidence, validate_report_citations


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
            "leverage": 0.6523824441586552,
            "current_ratio": 1.6084106999337462,
            "revenue_growth": None,
        },
        {
            "year": 2025,
            "revenue": 423701834000.0,
            "net_income": 72201282000.0,
            "roe": 0.1945988123473417,
            "roa": 0.07406569751172316,
            "leverage": 0.619392859502542,
            "current_ratio": 1.5976977528298284,
            "revenue_growth": 0.1704064660696822,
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


class EmptyNews:
    def list(self, stock_code):
        return []


class EmptyDocuments:
    def search(self, query, top_k, company_id=None):
        return []


def orchestrator(documents=None):
    return ResearchOrchestrator(
        CompanyResolver(FakeEFDW()),
        EmptyNews(),
        documents or EmptyDocuments(),
    )


def test_fixed_workflow_generates_traceable_report_without_fabricating_news():
    report = orchestrator().run("300750", "trace-test", top_k=3)
    sections = {section.section_id: section for section in report.sections}

    assert report.mode == "evidence_template"
    assert report.status == DataStatus.partial
    assert sections["news"].status == DataStatus.missing
    assert "不生成新闻事件" in sections["news"].content
    assert "423,701,834,000.00 元" in sections["financial"].content
    assert "0.194598812347" in sections["financial"].content
    assert sections["documents"].status == DataStatus.missing
    assert validate_report_citations(report) == []
    assert [trace.tool for trace in report.tool_trace] == [
        "resolve_company",
        "get_financial_metrics",
        "search_company_news",
        "analyze_financial_news",
        "retrieve_research_documents",
        "validate_evidence",
        "generate_research_report",
        "validate_report_citations",
    ]


def test_mineru_failure_degrades_only_document_branch():
    class FailedDocuments:
        def search(self, query, top_k, company_id=None):
            raise AdapterError("MinerU", "timeout", "测试超时")

    report = orchestrator(FailedDocuments()).run("300750", "trace-test")

    assert any(error.code == "timeout" for error in report.errors)
    assert report.company.company_id == "cn_share:300750"
    assert any(item.kind == "financial_metric" for item in report.evidence)
    sections = {section.section_id: section for section in report.sections}
    assert sections["documents"].status == DataStatus.missing


def test_research_document_is_not_rendered_as_company_announcement():
    class OneDocument:
        def search(self, query, top_k, company_id=None):
            return [RetrievedDocument(
                document_id="mineru:10:1",
                company_id=company_id,
                doc_name="学术文献.pdf",
                heading="研究方法",
                excerpt="文献中的实际片段",
                index=1,
                chunk_id=10,
                retrieval_score=0.03,
                recall_sources="向量+词法",
                source_locator="data/rag_index/chunks.jsonl#chunk_id=10",
            )]

    report = orchestrator(OneDocument()).run("300750", "trace-test")
    section = next(section for section in report.sections if section.section_id == "documents")

    assert "非企业公告" in section.title
    assert "不作为该公司公告" in section.content
    assert validate_report_citations(report) == []


def test_evidence_validator_rejects_non_efdw_financial_value():
    item = EvidenceItem(
        evidence_id="efdw:300750:2025:roe",
        kind="financial_metric",
        company_id="cn_share:300750",
        source="External LLM",
        source_locator="generated",
        title="伪造 ROE",
        value=9.99,
        period="2025",
    )
    valid, issues = validate_evidence([item])

    assert valid == []
    assert issues[0].code == "evidence_validation_failed"


def test_citation_validator_detects_unknown_evidence():
    report = orchestrator().run("300750", "trace-test")
    section = report.sections[1]
    tampered = section.model_copy(update={
        "content": section.content + " [efdw:300750:2099:roe]",
    })
    report = report.model_copy(update={
        "sections": [tampered if item.section_id == section.section_id else item for item in report.sections],
    })

    issues = validate_report_citations(report)

    assert any(issue.code == "unknown_citation" for issue in issues)


def test_unresolved_company_does_not_generate_empty_success_report():
    class NoMatchEFDW(FakeEFDW):
        def resolve_name(self, name):
            return {"raw_name": name, "stkcd": "—", "match_type": "No Match", "score": 0.0}

    workflow = ResearchOrchestrator(
        CompanyResolver(NoMatchEFDW()),
        EmptyNews(),
        EmptyDocuments(),
    )
    with pytest.raises(AdapterError, match="无法确认企业"):
        workflow.run("不存在的企业", "trace-test")

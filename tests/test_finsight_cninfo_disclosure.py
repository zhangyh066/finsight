import base64
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.cninfo_disclosure import (
    CninfoDisclosureClient,
    CninfoDisclosureService,
    CninfoPdfDownloader,
    CninfoPdfExtractor,
    DisclosureError,
    document_type,
    parse_cninfo_item,
    reporting_period,
    with_pdf_content,
)
from app.finsight.company_store import CompanyRepository
from app.finsight.models import ResearchBoardRequest
from app.finsight.relevance import assess_company_relevance
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.router import create_finsight_router
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)


def row(announcement_id="1225722915", title="关于控股股东无偿捐赠部分公司股份的公告", date="2026-12-11 20:22:26"):
    return {
        "代码": "300750",
        "简称": "宁德时代",
        "公告标题": title,
        "公告时间": date,
        "公告链接": (
            "http://www.cninfo.com.cn/new/disclosure/detail?stockCode=300750"
            f"&announcementId={announcement_id}&orgId=GD165627&announcementTime={date}"
        ),
    }


def test_parse_cninfo_preserves_official_identity_document_type_and_local_pdf_date():
    record = parse_cninfo_item(row(date="2026-12-02 00:30:00"), NOW)
    assert record.source_type == "exchange_disclosure"
    assert record.document_id == "1225722915"
    assert record.source_item_id == "1225722915"
    assert record.document_type == "temporary_announcement"
    assert "2026-12-02/1225722915.PDF" in str(record.document_url)
    assert record.published_at == datetime(2026, 12, 1, 16, 30, tzinfo=timezone.utc)
    assert record.content_scope == "metadata_only"
    assert record.content_rights == "excerpt_only"


def test_cninfo_document_types_and_reporting_periods_are_explicit():
    annual = parse_cninfo_item(row(title="2025年年度报告摘要"), NOW)
    monthly = parse_cninfo_item(row(title="H股公告（截至2026年11月30日止股份发行人的证券变动月报表）"), NOW)
    assert annual.document_type == "annual_report"
    assert annual.reporting_period == "2025"
    assert monthly.document_type == "h_share_announcement"
    assert monthly.reporting_period == "2026-11"
    assert document_type("2026年第一季度报告") == "quarterly_report"
    assert reporting_period("2026年第三季度报告") == "2026Q3"


def test_pdf_failure_keeps_metadata_without_inventing_content():
    original = parse_cninfo_item(row(), NOW)
    record = with_pdf_content(original, "", "DisclosureError")
    assert record.content == ""
    assert record.content_scope == "metadata_only"
    assert record.content_hash is None
    assert record.processing_status == "partial"
    assert any("不执行正文模型分析" in item for item in record.limitations)


class Frame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient):
        assert orient == "records"
        return self.rows


class Module:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def stock_zh_a_disclosure_report_cninfo(self, **kwargs):
        self.calls.append(kwargs)
        return Frame(self.rows)


class Downloader:
    def fetch(self, _url):
        return b"%PDF-fixture"


class Extractor:
    def extract(self, _payload):
        return {"text": "宁德时代新能源科技股份有限公司关于合作备案的公告。", "llm_called": False}


def test_cninfo_client_collects_real_contract_and_limits_without_losing_metadata():
    module = Module([
        row("1225704396", "关于回购公司A股股份的进展公告", "2026-12-02 19:56:10"),
        row(),
    ])
    client = CninfoDisclosureClient(module=module, downloader=Downloader(), extractor=Extractor())
    result = client.fetch("300750", limit=1, start_date="20261101", end_date="20261214")
    assert result.fetched_count == 2
    assert result.not_collected_count == 1
    assert result.metadata_only_count == 0
    assert len(result.records) == 1
    assert result.records[0].document_id == "1225722915"
    assert result.records[0].content_scope == "excerpt"
    assert "宁德时代" in result.records[0].content
    assert module.calls[0]["start_date"] == "20261101"
    assert module.calls[0]["market"] == "沪深京"


def test_cninfo_client_rejects_invalid_date_before_calling_upstream():
    module = Module([])
    client = CninfoDisclosureClient(module=module, downloader=Downloader(), extractor=Extractor())
    with pytest.raises(DisclosureError, match="有效的 YYYYMMDD"):
        client.fetch("300750", start_date="20260230", end_date="20261214")
    assert module.calls == []


def test_cninfo_service_saves_disclosures_and_marks_partial_body_coverage(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    companies.register("300750", "宁德时代")

    class Client:
        def fetch(self, *_args):
            record = with_pdf_content(
                parse_cninfo_item(row(), NOW),
                "宁德时代新能源科技股份有限公司关于合作备案的公告。",
            )
            return SimpleNamespace(
                records=[record, parse_cninfo_item(row("1225704396", date="2026-12-02 19:56:10"), NOW)],
                errors=[],
                fetched_count=2,
                not_collected_count=0,
                metadata_only_count=1,
            )

    result = CninfoDisclosureService(store, companies=companies, client=Client()).collect("300750", 10)
    assert result.status == "partial"
    assert result.accepted_count == 2
    assert result.inserted_count == 2
    assert result.fetched_count == 2
    assert result.error_count == 0
    assert companies.news_count("300750") == 2
    assert any("1 份公告仅保存元数据" in item for item in result.limitations)


def test_pdf_extractor_isolated_worker_clears_llm_environment(tmp_path):
    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    captured = {}

    def runner(_command, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps({"text": "公告正文", "llm_called": False}),
            stderr="",
        )

    extractor = CninfoPdfExtractor(python, runner=runner)
    result = extractor.extract(b"%PDF-test")
    assert result["text"] == "公告正文"
    assert captured["env"]["CUDA_VISIBLE_DEVICES"] == ""
    assert captured["env"]["HF_HUB_OFFLINE"] == "1"
    assert base64.b64decode(json.loads(captured["input"])["pdf_base64"]) == b"%PDF-test"


def test_pdf_downloader_rejects_non_official_host():
    downloader = CninfoPdfDownloader()
    with pytest.raises(DisclosureError, match="pdf_url_not_allowed"):
        downloader.fetch("https://example.com/report.pdf")


def test_cninfo_collection_api_uses_injected_service(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    companies.register("300750", "宁德时代")

    class Client:
        def fetch(self, *_args):
            record = with_pdf_content(parse_cninfo_item(row(), NOW), "宁德时代公告正文")
            return SimpleNamespace(
                records=[record], errors=[], fetched_count=1,
                not_collected_count=0, metadata_only_count=0,
            )

    service = CninfoDisclosureService(store, companies=companies, client=Client())
    app = FastAPI()
    app.include_router(create_finsight_router(store, object(), disclosures=service))
    client = TestClient(app)
    response = client.post("/api/finsight/disclosures/cninfo/collections", json={
        "stock_code": "300750", "limit": 1,
        "start_date": "20261101", "end_date": "20261214",
    })
    assert response.status_code == 200
    assert response.json()["accepted_count"] == 1
    assert response.json()["fetched_count"] == 1
    assert client.post("/api/finsight/disclosures/cninfo/collections", json={
        "stock_code": "000001", "limit": 1,
    }).status_code == 404


def test_official_disclosure_does_not_require_company_name_in_generic_title(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("300750", "宁德时代")
    record = with_pdf_content(
        parse_cninfo_item(row(), NOW),
        "宁德时代新能源科技股份有限公司（300750）关于控股股东无偿捐赠部分公司股份的公告。",
    )
    store.upsert(record)
    association = companies.associate(company, record, NOW)
    assessment = assess_company_relevance(company, record, association.match_type)
    assert assessment.level == "headline"
    upstream = association.model_copy(update={"match_type": "upstream_only"})
    assert assess_company_relevance(company, record, upstream.match_type).level == "mention"

    board = FinSightResearchBoardService(store, companies).generate(
        ResearchBoardRequest(stock_code="300750", question="官方公告研究")
    )
    assert board.coverage["direct_material_count"] == 1
    article = next(item for item in board.evidence if item.kind == "news_article")
    assert article.value["document_id"] == "1225722915"
    assert article.value["document_type"] == "temporary_announcement"
    assert article.value["document_url"].endswith("1225722915.PDF")

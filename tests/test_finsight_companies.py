from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.finsight.companies import FinSightCompanyService
from app.finsight.company_store import CompanyRepository
from app.finsight.models import CollectionRun
from app.finsight.router import create_finsight_router
from app.finsight.stock_news import parse_stock_news_item
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)


def make_record(url="http://finance.eastmoney.com/a/shared.html", content="宁德时代与平安银行发布公告。"):
    return parse_stock_news_item({
        "关键词": "300750",
        "新闻标题": "跨公司真实材料",
        "新闻内容": content,
        "发布时间": "2026-12-08 09:30:00",
        "文章来源": "证券时报",
        "新闻链接": url,
    }, "300750", NOW)


def run(stock_code, status="available", inserted=1):
    return CollectionRun(
        run_id=uuid4().hex,
        source_id="eastmoney_stock_news",
        feed_id="eastmoney_stock_news",
        started_at=NOW,
        finished_at=NOW,
        status=status,
        fetched_count=inserted,
        accepted_count=inserted,
        inserted_count=inserted,
        errors=[] if status != "error" else ["upstream failed"],
        error_count=0 if status != "error" else 1,
    )


def test_shared_news_keeps_independent_company_associations(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    catl = repository.register("300750", "宁德时代")
    bank = repository.register("000001", "平安银行")
    record = make_record()
    store.upsert(record)
    first = repository.associate(catl, record, NOW)
    second = repository.associate(bank, record, NOW)
    assert first.company_id == "cn_share:300750"
    assert second.company_id == "cn_share:000001"
    assert first.match_type == second.match_type == "company_name"
    assert repository.news_count("300750") == 1
    assert repository.news_count("000001") == 1
    assert repository.news("300750")[0].news_id == repository.news("000001")[0].news_id


def test_association_is_idempotent_and_preserves_first_collection_time(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    company = repository.register("300750", "宁德时代")
    record = make_record(content="宁德时代公告")
    store.upsert(record)
    repository.associate(company, record, NOW)
    repository.associate(company, record, NOW + timedelta(days=1))
    item = repository.news("300750")[0]
    assert repository.news_count("300750") == 1
    assert item.first_collected_at == NOW
    assert item.last_collected_at == NOW + timedelta(days=1)
    assert item.match_type == "company_name"
    assert item.matched_alias == "宁德时代"


def test_upstream_association_does_not_fabricate_direct_company_match(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    company = repository.register("300750", "宁德时代")
    record = make_record(content="其他公司的行业报道")
    store.upsert(record)
    item = repository.associate(company, record, NOW)
    assert item.match_type == "upstream_only"
    assert item.matched_alias is None


def test_disable_preserves_history_and_does_not_reenable_on_restart(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    company = repository.register("300750", "宁德时代")
    record = make_record()
    store.upsert(record)
    repository.associate(company, record, NOW)
    assert repository.disable("300750").enabled is False
    restarted = CompanyRepository(store)
    assert restarted.get("300750").enabled is False
    assert restarted.news_count("300750") == 1
    assert restarted.list() == []
    assert len(restarted.list(include_disabled=True)) == 1


def test_legacy_migration_preserves_user_company_name(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    record = make_record().model_copy(update={"source_item_id": "300750"})
    store.upsert(record)
    repository = CompanyRepository(store)
    assert repository.get("300750").display_name == "300750"
    repository.register("300750", "宁德时代")
    restarted = CompanyRepository(store)
    assert restarted.get("300750").display_name == "宁德时代"
    assert restarted.get("300750").name_source == "user_provided"
    assert restarted.news_count("300750") == 1


class FakeBatchStockNews:
    def __init__(self):
        self.calls = []

    def collect(self, stock_code, limit, company):
        self.calls.append((stock_code, limit, company.display_name))
        if stock_code == "000002":
            return run(stock_code, status="error", inserted=0)
        return run(stock_code)


def test_batch_is_serial_and_one_failure_does_not_cancel_remaining_companies(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    for code, name in [("300750", "宁德时代"), ("000002", "失败企业"), ("000001", "平安银行")]:
        repository.register(code, name)
    stock_news = FakeBatchStockNews()
    result = FinSightCompanyService(repository, stock_news).collect(limit=5)
    assert [call[0] for call in stock_news.calls] == ["000001", "000002", "300750"]
    assert all(call[1] == 5 for call in stock_news.calls)
    assert result.company_count == 3
    assert result.succeeded_count == 2
    assert result.failed_count == 1
    assert result.status == "partial"
    assert result.inserted_count == 2
    assert any("000002" in error for error in result.errors)


def test_empty_watchlist_is_an_explicit_noop(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    result = FinSightCompanyService(repository, FakeBatchStockNews()).collect()
    assert result.status == "available"
    assert result.company_count == 0
    assert result.runs == []
    assert any("未生成替代新闻" in item for item in result.limitations)


class FakeApiStockNews:
    def __init__(self, store, repository):
        self.store = store
        self.repository = repository

    def collect(self, stock_code, limit, company=None):
        record = make_record(
            url=f"http://finance.eastmoney.com/a/{stock_code}.html",
            content=f"{company.display_name} {stock_code} 公告",
        )
        self.store.upsert(record)
        self.repository.associate(company, record, NOW)
        return run(stock_code)


def test_company_api_supports_watchlist_serial_collection_and_news(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    repository = CompanyRepository(store)
    app = FastAPI()
    app.include_router(create_finsight_router(
        store,
        object(),
        stock_news=FakeApiStockNews(store, repository),
        companies=repository,
    ))
    client = TestClient(app)
    for code, name in [("300750", "宁德时代"), ("000001", "平安银行")]:
        response = client.put(f"/api/finsight/companies/{code}", json={"display_name": name})
        assert response.status_code == 200
    batch = client.post("/api/finsight/companies/collections", json={"limit": 5})
    assert batch.status_code == 200
    assert batch.json()["company_count"] == 2
    assert batch.json()["succeeded_count"] == 2
    companies = client.get("/api/finsight/companies").json()
    assert len(companies) == 2
    assert all(company["news_count"] == 1 for company in companies)
    news = client.get("/api/finsight/companies/300750/news")
    assert news.status_code == 200
    assert news.json()["total"] == 1
    assert news.json()["items"][0]["match_type"] == "stock_code"
    assert client.post(
        "/api/finsight/companies/collections", json={"stock_code": "999999"}
    ).status_code == 404
    assert client.put(
        "/api/finsight/companies/300750", json={"display_name": " "}
    ).status_code == 422
    disabled = client.delete("/api/finsight/companies/300750")
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False
    assert client.get("/api/finsight/companies/300750/news").json()["total"] == 1

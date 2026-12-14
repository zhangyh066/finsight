from datetime import datetime, timezone

from app.finsight.akshare_feeds import AKSHARE_FEEDS, AkShareFeedService
from app.finsight.company_store import CompanyRepository
from app.finsight.models import CompanyCollectionBatch, ResearchRunRequest
from app.finsight.stock_news import StockNewsFetchResult
from app.finsight.research_board import FinSightResearchBoardService
from app.finsight.research_run import ResearchRunService
from app.finsight.akshare_feeds import parse_akshare_feed_item
from app.finsight.store import SQLiteFinSightStore


NOW = datetime(2026, 12, 14, 2, 0, tzinfo=timezone.utc)
EM = AKSHARE_FEEDS[0]


def row():
    return {
        "标题": "招商银行发布新的业务公告",
        "内容": "招商银行发布新的业务公告。",
        "摘要": "招商银行发布新的业务公告。",
        "发布时间": "2026-12-12 09:30:00",
        "链接": "https://finance.eastmoney.com/a/cmb-channel.html",
    }


def collection_batch(feed_id="eastmoney_stock_news", status="available"):
    return CompanyCollectionBatch(
        batch_id="batch:channels",
        status=status,
        started_at=NOW,
        finished_at=NOW,
        company_count=1,
        succeeded_count=1,
        failed_count=0,
        inserted_count=0,
        unchanged_count=1,
        updated_count=0,
        runs=[],
        errors=[],
        limitations=[],
    )


def test_channel_collection_associates_only_direct_company_matches(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    company = companies.register("600036", "招商银行")
    record = parse_akshare_feed_item(row(), EM, NOW)
    other = companies.register("300750", "宁德时代")

    class Client:
        def fetch(self, *_args):
            return StockNewsFetchResult([record], [], 1)

    result = AkShareFeedService(store, Client(), companies=companies).collect(
        "akshare_global_em", 1, company=company
    )
    assert result.status == "available"
    assert companies.news("600036")[0].match_type == "company_name"
    assert companies.news_count("300750") == 0
    assert other.stock_code == "300750"


def test_one_channel_failure_does_not_block_other_sources_or_research(tmp_path):
    store = SQLiteFinSightStore(tmp_path / "finsight.db")
    companies = CompanyRepository(store)
    record = parse_akshare_feed_item(row(), EM, NOW)

    class Client:
        def fetch(self, *_args):
            return StockNewsFetchResult([record], [], 1)

    channel_service = AkShareFeedService(store, Client(), companies=companies)

    def collect_channel(feed_id, _limit, company):
        if feed_id == "akshare_global_futu":
            raise RuntimeError("channel unavailable")
        return channel_service.collect(feed_id, _limit, company=company)

    runs = ResearchRunService(
        store,
        companies,
        FinSightResearchBoardService(store, companies),
        collector=lambda *_args: collection_batch(),
        disclosure_collector=lambda *_args: collection_batch(),
        channel_collector=collect_channel,
        channels=("akshare_global_em", "akshare_global_futu"),
        step_runner=lambda step: (
            {
                "runs": [], "stopped_early": False,
                "analysis_stats": {
                    "fully_analyzed_news_count": 1, "news_total": 1,
                    "unanalyzed_news_count": 0, "partially_analyzed_news_count": 0,
                },
            } if step.name == "analysis" else {"status": {"n_documents": 1, "current": True}}
        ),
        scheduler=lambda target: target(),
    )
    result = runs.start(ResearchRunRequest(
        stock_code="600036", company_name="招商银行", question="招商银行近期经营怎么样？",
    ))
    assert result.status == "partial"
    assert result.board is not None
    assert "collection:akshare_global_futu:RuntimeError" in result.errors
    assert any("东方财富·全球财经快讯" in step.summary for step in result.steps)
    assert result.board.coverage["direct_material_count"] == 1
    assert result.board.evidence[0].source == "东方财富"

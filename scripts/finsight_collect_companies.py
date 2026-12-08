import argparse
import json

from app.config import settings
from app.finsight.companies import FinSightCompanyService
from app.finsight.company_store import CompanyRepository
from app.finsight.stock_news import AkShareStockNewsService
from app.finsight.store import SQLiteFinSightStore


def main():
    parser = argparse.ArgumentParser(description="按企业关注列表串行采集 AKShare 个股新闻")
    parser.add_argument("--stock-code", help="可选六位股票代码；省略时采集全部启用企业")
    parser.add_argument("--limit", type=int, default=100, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    store = SQLiteFinSightStore(settings.finsight_db_path)
    companies = CompanyRepository(store)
    stock_news = AkShareStockNewsService(store, companies=companies)
    try:
        result = FinSightCompanyService(companies, stock_news).collect(
            stock_code=args.stock_code, limit=args.limit
        )
    except (KeyError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0 if result.status != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())

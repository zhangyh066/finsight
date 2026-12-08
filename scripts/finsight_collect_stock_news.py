import argparse
import json

from app.config import settings
from app.finsight.company_store import CompanyRepository
from app.finsight.stock_news import AkShareStockNewsService
from app.finsight.store import SQLiteFinSightStore


def main():
    parser = argparse.ArgumentParser(description="通过 AKShare 采集真实个股新闻摘要与来源")
    parser.add_argument("--stock-code", required=True, help="六位股票代码，例如 300750")
    parser.add_argument("--limit", type=int, default=100, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args()
    store = SQLiteFinSightStore(settings.finsight_db_path)
    companies = CompanyRepository(store)
    result = AkShareStockNewsService(store, companies=companies).collect(
        args.stock_code, args.limit
    )
    print(json.dumps(result.model_dump(mode="json"), ensure_ascii=False, indent=2))
    return 0 if result.status != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import json
from pathlib import Path

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.config import settings
from app.services.news_migration import migrate_jsonl


def main() -> None:
    parser = argparse.ArgumentParser(description="将平台旧 JSONL 新闻幂等迁移到 SQLite")
    parser.add_argument("--source", type=Path, default=settings.data_dir / "news.jsonl")
    parser.add_argument("--database", type=Path, default=settings.news_db_path)
    args = parser.parse_args()
    store = SQLiteNewsStore(args.database)
    result = migrate_jsonl(args.source, store)
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

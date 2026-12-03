import argparse
import json
from pathlib import Path

from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description="重建平台材料的内容指纹与 duplicate_of 关系")
    parser.add_argument("--database", type=Path, default=settings.news_db_path)
    args = parser.parse_args()
    store = SQLiteNewsStore(args.database)
    result = store.rebuild_all_duplicates()
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

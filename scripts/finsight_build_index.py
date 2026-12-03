import json

from app.config import settings
from app.finsight.retrieval import BgeNewsRetrieval
from app.finsight.store import SQLiteFinSightStore


def main():
    store = SQLiteFinSightStore(settings.finsight_db_path)
    records = store.list(limit=100000)
    retrieval = BgeNewsRetrieval(
        settings.mineru_root,
        settings.mineru_python,
        settings.data_dir,
        settings.finsight_retrieval_timeout_seconds,
    )
    result = retrieval.build(records)
    status = retrieval.status(records)
    print(json.dumps({
        "build": result,
        "status": status.model_dump(mode="json"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

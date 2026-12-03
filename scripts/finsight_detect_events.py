import json

from app.config import settings
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.store import SQLiteFinSightStore


def main():
    store = SQLiteFinSightStore(settings.finsight_db_path)
    service = FinSightEventService(EventRepository(store), settings.data_dir / "finsight_news_index")
    run = service.detect(store.list(limit=100000))
    candidates = service.repository.list_candidates(limit=20)
    print(json.dumps({
        "run": run.model_dump(mode="json"),
        "top_candidates": [candidate.model_dump(mode="json") for candidate in candidates],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

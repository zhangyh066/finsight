import json

from app.config import settings
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import TopicRepository
from app.finsight.topics import FinSightTopicService


def main():
    store = SQLiteFinSightStore(settings.finsight_db_path)
    events = FinSightEventService(EventRepository(store), settings.data_dir / "finsight_news_index")
    repository = TopicRepository(store, TOPIC_DEFINITIONS)
    service = FinSightTopicService(repository, events)
    run = service.build(store.list(limit=100000))
    print(json.dumps({
        "run": run.model_dump(mode="json"),
        "topics": [topic.model_dump(mode="json") for topic in service.list()],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

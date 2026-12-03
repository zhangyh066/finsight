import argparse
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings
from app.finsight.briefing_store import BriefingRepository
from app.finsight.briefings import FinSightBriefingService
from app.finsight.event_store import EventRepository
from app.finsight.events import FinSightEventService
from app.finsight.store import SQLiteFinSightStore
from app.finsight.topic_definitions import TOPIC_DEFINITIONS
from app.finsight.topic_store import TopicRepository
from app.finsight.topics import FinSightTopicService


def main():
    parser = argparse.ArgumentParser(description="生成指定日期的确定性 FinSight 财经简报")
    parser.add_argument("--date", default=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat())
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 11))
    args = parser.parse_args()
    store = SQLiteFinSightStore(settings.finsight_db_path)
    events = FinSightEventService(EventRepository(store), settings.data_dir / "finsight_news_index")
    topics = FinSightTopicService(TopicRepository(store, TOPIC_DEFINITIONS), events)
    service = FinSightBriefingService(BriefingRepository(store), events, topics)
    briefing = service.generate(args.date, args.top_k)
    print(json.dumps(briefing.model_dump(mode="json"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

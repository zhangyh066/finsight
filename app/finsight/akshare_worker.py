import json

from app.finsight.akshare_feeds import FEED_BY_ID, parse_akshare_feed_item
from app.schemas import utc_now


def main():
    request = json.load(__import__("sys").stdin)
    definition = FEED_BY_ID[request["feed_id"]]
    limit = request["limit"]
    import akshare as ak

    frame = getattr(ak, definition.method)()
    rows = frame.head(definition.source.max_items).to_dict(orient="records")
    records = []
    errors = []
    collected_at = utc_now()
    for index, row in enumerate(rows):
        try:
            records.append(parse_akshare_feed_item(row, definition, collected_at))
        except (ValueError, TypeError) as exc:
            errors.append(f"item[{index}]：{exc}")
    selected = records[:limit]
    print(json.dumps({
        "records": [record.model_dump(mode="json") for record in selected],
        "errors": errors,
        "fetched_count": len(rows),
        "not_collected_count": max(0, len(records) - len(selected)),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()

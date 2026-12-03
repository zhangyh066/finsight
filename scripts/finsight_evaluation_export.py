import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from pathlib import Path

from app.config import settings
from app.finsight.evaluation import GUIDELINES_VERSION, build_annotation_record
from app.finsight.models import NewsItem


def write_protected(path: Path, payload: str) -> str:
    if path.exists():
        if path.read_text(encoding="utf-8") == payload:
            return "already_current"
        raise FileExistsError("标注文件已存在且内容不同，拒绝覆盖可能的人工修改")
    path.write_text(payload, encoding="utf-8", newline="\n")
    return "created"


def main():
    parser = argparse.ArgumentParser(description="导出 FinSight 未标注人工评估种子，模型预测不充当金标")
    parser.add_argument("--limit", type=int, default=30, choices=range(1, 101))
    parser.add_argument("--output-dir", type=Path, default=settings.data_dir / "evaluation")
    args = parser.parse_args()
    uri = f"file:{settings.finsight_db_path.as_posix()}?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    connection.execute("PRAGMA query_only=ON")
    news = {
        row[0]: NewsItem.model_validate_json(row[1])
        for row in connection.execute("SELECT news_id,record_json FROM news").fetchall()
    }
    history = [
        AnalysisResult.model_validate_json(row[0])
        for row in connection.execute("SELECT result_json FROM news_analysis").fetchall()
    ]
    connection.close()
    latest = {}
    for result in history:
        if result.news_id not in news or result.input_hash != news[result.news_id].content_hash:
            continue
        if result.status != "completed":
            continue
        key = (result.news_id, result.task)
        if key not in latest or result.retrieved_at > latest[key].retrieved_at:
            latest[key] = result
    by_news = {}
    for (news_id, task), result in latest.items():
        by_news.setdefault(news_id, {})[task] = result
    complete = [
        (news[news_id], results)
        for news_id, results in by_news.items()
        if len(results) == 3
    ]
    complete.sort(key=lambda item: (
        item[0].feed_id,
        item[0].published_at or item[0].collected_at,
        item[0].news_id,
    ), reverse=True)
    selected = complete[:args.limit]
    lines = [
        json.dumps(build_annotation_record(record, list(results.values())), ensure_ascii=False)
        for record, results in selected
    ]
    payload = "\n".join(lines) + ("\n" if lines else "")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = args.output_dir / "finsight_annotation_seed.jsonl"
    write_status = write_protected(dataset_path, payload)
    manifest = {
        "dataset": dataset_path.name,
        "guidelines_version": GUIDELINES_VERSION,
        "record_count": len(selected),
        "by_feed": dict(Counter(record.feed_id for record, _ in selected)),
        "evaluation_status": "unlabeled",
        "macro_f1": None,
        "write_status": write_status,
        "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        "limitations": [
            "人工标签均为 null，模型预测只供复核，不是金标。",
            "文本为 feed 摘要，评价仅限所展示文本，不补用外部事实。",
            "文件含来源内容，仅限本机研究，不公开再分发。",
        ],
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

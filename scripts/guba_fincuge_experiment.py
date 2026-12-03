import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

from app.adapters.fincuge_client import FinCUGEAdapter
from app.config import settings


REQUIRED_COLUMNS = {
    "platform", "symbol", "title", "post_time", "content", "url", "fetch_time", "is_noise"
}


def load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"CSV 缺少字段：{sorted(missing)}")
        rows = list(reader)
    for row in rows:
        if row["platform"] != "guba" or urlparse(row["url"]).hostname != "guba.eastmoney.com":
            raise ValueError("存在非股吧东方财富来源记录")
    return rows


def experiment_inputs(rows: list[dict[str, str]]) -> list[dict]:
    inputs = []
    for index, row in enumerate(rows):
        inputs.append({"input_kind": "title", "text": row["title"], "row": row, "row_index": index})
    seen = set()
    for index, row in enumerate(rows):
        content = row["content"].strip()
        if content in seen:
            continue
        seen.add(content)
        inputs.append({"input_kind": "content", "text": content, "row": row, "row_index": index})
    return inputs


def run(input_path: Path, output_dir: Path) -> dict:
    adapter = FinCUGEAdapter(settings.fincuge_base_url, settings.fincuge_timeout_seconds)
    adapter.health()
    inputs = experiment_inputs(load_rows(input_path))
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / "fincuge_results.jsonl"
    results = []
    for item in inputs:
        row = item["row"]
        outputs = adapter.analyze(item["text"], event_type="无")
        results.append({
            "input_kind": item["input_kind"],
            "row_index": item["row_index"],
            "symbol": row["symbol"],
            "url": row["url"],
            "post_time": row["post_time"],
            "fetch_time": row["fetch_time"],
            "source_noise_flag": row["is_noise"],
            "text": item["text"],
            "text_sha256": hashlib.sha256(item["text"].encode("utf-8")).hexdigest(),
            "outputs": outputs,
        })
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for result in results:
            handle.write(json.dumps(result, ensure_ascii=False) + "\n")

    summary = {
        "input_path": str(input_path),
        "result_path": str(output_path),
        "model_accuracy_computed": False,
        "total_inputs": len(results),
    }
    for input_kind in ("title", "content"):
        subset = [result for result in results if result["input_kind"] == input_kind]
        summary[input_kind] = {
            "count": len(subset),
            "emotion": dict(Counter(
                result["outputs"]["emotion"]["answer"] for result in subset
            )),
            "news_category": dict(Counter(
                result["outputs"]["newscat"]["answer"] for result in subset
            )),
            "decisions": {
                task: dict(Counter(
                    result["outputs"][task]["decision"] for result in subset
                ))
                for task in ("emotion", "newscat", "entity")
            },
        }
    summary["title_by_symbol"] = {}
    for symbol in sorted({row["symbol"] for row in load_rows(input_path)}):
        subset = [
            result for result in results
            if result["input_kind"] == "title" and result["symbol"] == symbol
        ]
        summary["title_by_symbol"][symbol] = dict(Counter(
            result["outputs"]["emotion"]["answer"] for result in subset
        ))
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="GitHub 股吧 CSV 的 FinCUGE 真实推理实验")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/experiments/guba/raw_posts_2026-03-15_guba.csv"),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/experiments/guba"),
    )
    args = parser.parse_args()
    summary = run(args.input, args.output_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

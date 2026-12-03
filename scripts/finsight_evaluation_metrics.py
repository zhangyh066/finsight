import argparse
import json
from pathlib import Path

from app.config import settings
from app.finsight.evaluation import build_evaluation_report


def main():
    parser = argparse.ArgumentParser(description="只读计算 FinSight 人工复核指标；未标注时返回 null")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=settings.data_dir / "evaluation" / "finsight_annotation_seed.jsonl",
    )
    args = parser.parse_args()
    records = [
        json.loads(line)
        for line in args.dataset.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    print(json.dumps(build_evaluation_report(records), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

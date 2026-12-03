from __future__ import annotations

import threading
from pathlib import Path

from app.adapters.errors import AdapterError
from app.schemas import NewsRecord


class NewsStore:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.path = data_dir / "news.jsonl"
        self._lock = threading.Lock()

    def save(self, record: NewsRecord) -> None:
        with self._lock:
            records = [item for item in self.list() if item.article.news_id != record.article.news_id]
            records.append(record)
            self._write_all(records)

    def get(self, news_id: str) -> NewsRecord | None:
        return next((record for record in self.list() if record.article.news_id == news_id), None)

    def list(self, company_id: str | None = None) -> list[NewsRecord]:
        if not self.path.exists():
            return []
        records = []
        try:
            with self.path.open(encoding="utf-8") as handle:
                for line_number, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    try:
                        records.append(NewsRecord.model_validate_json(line))
                    except ValueError as exc:
                        raise AdapterError(
                            "NewsStore",
                            "invalid_stored_record",
                            f"新闻记录第 {line_number} 行无法读取",
                        ) from exc
        except OSError as exc:
            raise AdapterError("NewsStore", "read_failed", "无法读取平台新闻记录") from exc
        if company_id is not None:
            records = [record for record in records if record.article.company_id == company_id]
        return sorted(records, key=lambda item: item.article.published_at, reverse=True)

    def _write_all(self, records: list[NewsRecord]) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                for item in records:
                    handle.write(item.model_dump_json() + "\n")
            temporary.replace(self.path)
        except OSError as exc:
            raise AdapterError("NewsStore", "write_failed", "无法保存平台新闻与分析结果") from exc

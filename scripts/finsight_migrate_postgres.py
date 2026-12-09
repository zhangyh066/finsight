import json
import os
from pathlib import Path

import numpy as np

from app.config import settings
from app.finsight.persistence import postgres_write
from app.finsight.pgvector_store import PgVectorNewsStore
from app.finsight.retrieval import BgeNewsRetrieval
from app.finsight.store import SQLiteFinSightStore


def main():
    store = SQLiteFinSightStore(settings.finsight_db_path)
    records = store.list(limit=100000)
    manifest = BgeNewsRetrieval.manifest(records)
    index_root = settings.data_dir / "finsight_news_index"
    pointer = index_root / "current.json"
    current = json.loads(pointer.read_text(encoding="utf-8"))
    if current["version"] != manifest:
        raise RuntimeError("文件索引与当前新闻清单不一致，禁止迁移")
    directory = index_root / manifest
    with np.load(directory / "vectors.npz", allow_pickle=False) as vectors:
        matrix = vectors["matrix"]
        news_ids = vectors["news_ids"].tolist()
    documents = [
        json.loads(line)
        for line in (directory / "documents.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(records) != len(documents) or len(records) != len(news_ids) or matrix.shape[0] != len(records):
        raise RuntimeError("新闻、索引文档和向量数量不一致，禁止迁移")
    record_by_id = {record.news_id: record for record in records}
    if set(record_by_id) != set(news_ids):
        raise RuntimeError("新闻 ID 集合与索引不一致，禁止迁移")
    dsn = os.getenv("FIP_FINSIGHT_PG_DSN", "postgresql://postgres@127.0.0.1:5433/finsight")
    postgres = PgVectorNewsStore(dsn)
    postgres.initialize()
    model_name = "BAAI/bge-small-zh-v1.5"
    with postgres_write(postgres) as connection:
        for news_id, embedding in zip(news_ids, matrix):
            postgres.upsert(
                record_by_id[news_id], embedding.tolist(), manifest, model_name,
                connection=connection, document_count=len(records),
            )
    verification = postgres.verify(manifest, news_ids[0])
    print(json.dumps({
        "status": (
            "available"
            if verification["top1_matches"] and verification["snapshot_document_count"] == len(records)
            else "error"
        ),
        "migrated_count": len(records),
        "manifest_hash": manifest,
        "dimensions": int(matrix.shape[1]),
        "model_name": model_name,
        "verification": verification,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

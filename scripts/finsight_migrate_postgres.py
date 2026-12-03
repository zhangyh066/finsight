import json
import os
from pathlib import Path

import numpy as np

from app.config import settings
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
    with postgres.connection_factory() as connection:
        with connection.transaction():
            for news_id in news_ids:
                record = record_by_id[news_id]
                embedding = matrix[news_ids.index(news_id)].tolist()
                connection.execute(
                    "INSERT INTO news (news_id,canonical_url,source_id,feed_id,title,content,published_at,"
                    "published_at_precision,collected_at,content_hash,content_scope,processing_status,"
                    "duplicate_of,record_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT(canonical_url) DO UPDATE SET source_id=excluded.source_id,"
                    "feed_id=excluded.feed_id,title=excluded.title,content=excluded.content,"
                    "published_at=excluded.published_at,published_at_precision=excluded.published_at_precision,"
                    "collected_at=excluded.collected_at,content_hash=excluded.content_hash,"
                    "content_scope=excluded.content_scope,processing_status=excluded.processing_status,"
                    "duplicate_of=excluded.duplicate_of,record_json=excluded.record_json",
                    (
                        record.news_id, record.canonical_url, record.source_id, record.feed_id,
                        record.title, record.content, record.published_at, record.published_at_precision,
                        record.collected_at, record.content_hash, record.content_scope,
                        record.processing_status, record.duplicate_of,
                        json.dumps(record.model_dump(mode="json"), ensure_ascii=False),
                    ),
                )
                connection.execute(
                    "INSERT INTO news_embeddings (news_id,input_hash,embedding,model_name,manifest_hash,dimensions) "
                    "VALUES (%s,%s,%s::vector,%s,%s,%s) ON CONFLICT(news_id) DO UPDATE SET "
                    "input_hash=excluded.input_hash,embedding=excluded.embedding,model_name=excluded.model_name,"
                    "manifest_hash=excluded.manifest_hash,dimensions=excluded.dimensions",
                    (
                        news_id, record.content_hash,
                        "[" + ",".join(f"{float(value):.9g}" for value in embedding) + "]",
                        model_name, manifest, matrix.shape[1],
                    ),
                )
            connection.execute(
                "INSERT INTO index_metadata (id,manifest_hash,n_documents,dimensions,model_name) "
                "VALUES (1,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET manifest_hash=excluded.manifest_hash,"
                "n_documents=excluded.n_documents,dimensions=excluded.dimensions,model_name=excluded.model_name",
                (manifest, len(records), matrix.shape[1], model_name),
            )
    verification = postgres.verify(manifest, news_ids[0])
    print(json.dumps({
        "status": "available" if verification["top1_matches"] else "error",
        "migrated_count": len(records),
        "manifest_hash": manifest,
        "dimensions": int(matrix.shape[1]),
        "model_name": model_name,
        "verification": verification,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

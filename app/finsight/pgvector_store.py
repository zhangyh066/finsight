import json

import psycopg
from psycopg.types.json import Jsonb

from app.finsight.persistence import postgres_write
from app.finsight.postgres_business import BUSINESS_SCHEMA


SCHEMA = """
CREATE TABLE IF NOT EXISTS news (
    news_id TEXT PRIMARY KEY,
    canonical_url TEXT UNIQUE NOT NULL,
    source_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TIMESTAMPTZ,
    published_at_precision TEXT,
    collected_at TIMESTAMPTZ NOT NULL,
    content_hash TEXT,
    content_scope TEXT NOT NULL,
    processing_status TEXT,
    duplicate_of TEXT,
    record_json JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS news_embeddings (
    news_id TEXT PRIMARY KEY REFERENCES news(news_id) ON DELETE CASCADE,
    input_hash TEXT NOT NULL,
    embedding vector(512) NOT NULL,
    model_name TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS index_metadata (
    id SMALLINT PRIMARY KEY,
    manifest_hash TEXT NOT NULL,
    n_documents INTEGER NOT NULL,
    dimensions INTEGER NOT NULL,
    model_name TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS news_index_documents (
    manifest_hash TEXT NOT NULL,
    news_id TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    embedding vector(512) NOT NULL,
    model_name TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    canonical_url TEXT NOT NULL,
    source_id TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TIMESTAMPTZ,
    record_json JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (manifest_hash,news_id)
);
"""


class PgVectorNewsStore:
    def __init__(self, dsn: str, connection_factory=None, connect_timeout: int = 5):
        if not 1 <= connect_timeout <= 60:
            raise ValueError("PostgreSQL connect_timeout 必须为 1–60 秒")
        self.dsn = dsn
        self.connection_factory = connection_factory or (
            lambda: psycopg.connect(dsn, connect_timeout=connect_timeout)
        )

    def initialize(self):
        with self.connection_factory() as connection:
            with connection.transaction():
                connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
                connection.execute(SCHEMA)
            connection.execute(BUSINESS_SCHEMA)

    def upsert(self, record, embedding, manifest_hash, model_name, connection=None, document_count=0):
        with postgres_write(self, connection) as connection:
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
                    Jsonb(record.model_dump(mode="json")),
                ),
            )
            connection.execute(
                "INSERT INTO news_embeddings (news_id,input_hash,embedding,model_name,manifest_hash,dimensions) "
                "VALUES (%s,%s,%s::vector,%s,%s,%s) ON CONFLICT(news_id) DO UPDATE SET "
                "input_hash=excluded.input_hash,embedding=excluded.embedding,model_name=excluded.model_name,"
                "manifest_hash=excluded.manifest_hash,dimensions=excluded.dimensions",
                (
                    record.news_id, record.content_hash,
                    "[" + ",".join(f"{float(value):.9g}" for value in embedding) + "]",
                    model_name, manifest_hash, len(embedding),
                ),
            )
            connection.execute(
                "INSERT INTO news_index_documents (manifest_hash,news_id,input_hash,embedding,model_name,"
                "dimensions,canonical_url,source_id,feed_id,title,content,published_at,record_json) "
                "VALUES (%s,%s,%s,%s::vector,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT(manifest_hash,news_id) DO UPDATE SET input_hash=excluded.input_hash,"
                "embedding=excluded.embedding,model_name=excluded.model_name,dimensions=excluded.dimensions,"
                "canonical_url=excluded.canonical_url,source_id=excluded.source_id,feed_id=excluded.feed_id,"
                "title=excluded.title,content=excluded.content,published_at=excluded.published_at,"
                "record_json=excluded.record_json",
                (
                    manifest_hash, record.news_id, record.content_hash,
                    "[" + ",".join(f"{float(value):.9g}" for value in embedding) + "]",
                    model_name, len(embedding), record.canonical_url, record.source_id,
                    record.feed_id, record.title, record.content, record.published_at,
                    Jsonb(record.model_dump(mode="json")),
                ),
            )
            connection.execute(
                "INSERT INTO index_metadata (id,manifest_hash,n_documents,dimensions,model_name) "
                "SELECT 1,%s,%s,%s,%s WHERE NOT EXISTS (SELECT 1 FROM index_metadata WHERE id=1) "
                "ON CONFLICT(id) DO NOTHING",
                (manifest_hash, document_count, len(embedding), model_name),
            )
            connection.execute(
                "UPDATE index_metadata SET manifest_hash=%s,n_documents=%s,dimensions=%s,model_name=%s WHERE id=1",
                (manifest_hash, document_count, len(embedding), model_name),
            )

    def set_document_count(self, count, model_name, manifest_hash):
        with postgres_write(self) as connection:
            connection.execute(
                "UPDATE index_metadata SET n_documents=%s,model_name=%s,manifest_hash=%s WHERE id=1",
                (count, model_name, manifest_hash),
            )

    def status(self, expected_manifest):
        with self.connection_factory() as connection:
            row = connection.execute(
                "SELECT m.manifest_hash,m.n_documents,m.dimensions,m.model_name,m.created_at,"
                "(SELECT COUNT(*) FROM news_index_documents d WHERE d.manifest_hash=m.manifest_hash) "
                "FROM index_metadata m WHERE id=1"
            ).fetchone()
        if row is None:
            return None
        return {
            "manifest_hash": row[0],
            "n_documents": row[1],
            "dimensions": row[2],
            "model_name": row[3],
            "created_at": row[4],
            "snapshot_complete": row[5] == row[1] and row[1] > 0,
            "current": row[0] == expected_manifest,
        }

    def search_semantic(self, vector, feed_id=None, source_id=None, published_after=None, published_before=None,
                        use_snapshots=False):
        if use_snapshots:
            return self._search_snapshot(vector, feed_id, source_id, published_after, published_before)
        clauses = ["n.content_hash=e.input_hash", "e.manifest_hash=(SELECT manifest_hash FROM index_metadata WHERE id=1)"]
        parameters = ["[" + ",".join(f"{float(value):.9g}" for value in vector) + "]"]
        if feed_id:
            clauses.append("n.feed_id=%s")
            parameters.append(feed_id)
        if source_id:
            clauses.append("n.source_id=%s")
            parameters.append(source_id)
        if published_after:
            clauses.append("n.published_at>=%s")
            parameters.append(published_after)
        if published_before:
            clauses.append("n.published_at<=%s")
            parameters.append(published_before)
        with self.connection_factory() as connection:
            rows = connection.execute(
                "SELECT n.news_id,n.canonical_url,n.source_id,n.feed_id,n.title,n.content,n.published_at,"
                "n.record_json,1-(e.embedding <=> %s::vector) AS semantic_score "
                "FROM news n JOIN news_embeddings e ON n.news_id=e.news_id WHERE " + " AND ".join(clauses),
                parameters,
            ).fetchall()
        columns = [
            "news_id", "canonical_url", "source_id", "feed_id", "title", "content",
            "published_at", "record_json", "semantic_score",
        ]
        return [dict(zip(columns, row)) for row in rows]

    def _search_snapshot(self, vector, feed_id, source_id, published_after, published_before):
        clauses = ["d.manifest_hash=(SELECT manifest_hash FROM index_metadata WHERE id=1)"]
        parameters = ["[" + ",".join(f"{float(value):.9g}" for value in vector) + "]"]
        if feed_id:
            clauses.append("d.feed_id=%s")
            parameters.append(feed_id)
        if source_id:
            clauses.append("d.source_id=%s")
            parameters.append(source_id)
        if published_after:
            clauses.append("d.published_at>=%s")
            parameters.append(published_after)
        if published_before:
            clauses.append("d.published_at<=%s")
            parameters.append(published_before)
        with self.connection_factory() as connection:
            rows = connection.execute(
                "SELECT d.news_id,d.canonical_url,d.source_id,d.feed_id,d.title,d.content,d.published_at,"
                "d.record_json,1-(d.embedding <=> %s::vector) AS semantic_score,d.record_json AS snapshot_record "
                "FROM news_index_documents d WHERE " + " AND ".join(clauses),
                parameters,
            ).fetchall()
        columns = [
            "news_id", "canonical_url", "source_id", "feed_id", "title", "content",
            "published_at", "record_json", "semantic_score", "snapshot_record",
        ]
        return [dict(zip(columns, row)) for row in rows]

    def verify(self, expected_manifest, expected_news_id):
        with self.connection_factory() as connection:
            counts = connection.execute(
                "SELECT (SELECT COUNT(*) FROM news),(SELECT COUNT(*) FROM news_embeddings),"
                "(SELECT COUNT(*) FROM news_index_documents "
                "WHERE manifest_hash=(SELECT manifest_hash FROM index_metadata WHERE id=1))"
            ).fetchone()
            row = connection.execute(
                "SELECT n.news_id,1-(e.embedding <=> (SELECT embedding FROM news_embeddings WHERE news_id=%s)) "
                "FROM news_embeddings e JOIN news n ON n.news_id=e.news_id "
                "WHERE e.manifest_hash=(SELECT manifest_hash FROM index_metadata WHERE id=1) "
                "ORDER BY e.embedding <=> (SELECT embedding FROM news_embeddings WHERE news_id=%s) LIMIT 1",
                (expected_news_id, expected_news_id),
            ).fetchone()
        return {
            "news_count": counts[0],
            "embedding_count": counts[1],
            "snapshot_document_count": counts[2],
            "expected_news_id": expected_news_id,
            "top1_news_id": row[0] if row else None,
            "top1_matches": bool(row and row[0] == expected_news_id),
            "cosine_similarity": row[1] if row else None,
        }

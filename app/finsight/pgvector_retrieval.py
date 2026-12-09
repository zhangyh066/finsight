from app.finsight.models import RetrievalResponse, RetrievalStatus
from app.finsight.retrieval import BgeNewsRetrieval, RetrievalError


class PgVectorRetrieval:
    def __init__(self, store, encoder):
        self.store = store
        self.encoder = encoder

    @staticmethod
    def manifest(records):
        return BgeNewsRetrieval.manifest(records)

    def status(self, records) -> RetrievalStatus:
        expected = self.manifest(records)
        try:
            result = self.store.status(expected)
            if result is None:
                return RetrievalStatus(status="missing", limitations=["PostgreSQL 中尚无新闻向量索引。"])
            snapshot_complete = result.get("snapshot_complete", False)
            limitations = ["索引位于 PostgreSQL + pgvector，不使用文件索引替代。"]
            if not result["current"]:
                limitations.append(
                    "最后成功快照包含独立证据，可查询但不代表最新采集。"
                    if snapshot_complete else
                    "旧格式 pgvector 索引没有独立快照证据；请重新迁移一次，不能用当前正文替代。"
                )
            return RetrievalStatus(
                status="available" if result["current"] else "stale",
                n_documents=result["n_documents"],
                manifest_hash=result["manifest_hash"],
                model_name=result["model_name"],
                dimensions=result["dimensions"],
                current=result["current"],
                snapshot_created_at=result.get("created_at"),
                snapshot_complete=snapshot_complete,
                limitations=limitations,
            )
        except Exception as exc:
            return RetrievalStatus(status="error", limitations=[f"PostgreSQL 状态检查失败：{type(exc).__name__}"])

    def search(self, records, query, top_k=5, feed_id=None, source_id=None,
               published_after=None, published_before=None, require_current=False) -> RetrievalResponse:
        expected = self.manifest(records)
        status = self.store.status(expected)
        if status is None:
            raise RetrievalError("index_missing", "PostgreSQL 中尚无新闻向量索引")
        snapshot_complete = status.get("snapshot_complete", False)
        if not status["current"] and (require_current or not snapshot_complete):
            raise RetrievalError("index_stale", "当前 pgvector 快照不可用或缺少独立证据，请重新迁移索引")
        result = self.encoder._run({
            "action": "analyze_query",
            "allowed_root": str(self.encoder.allowed_root),
            "query": query,
        })
        if result.get("llm_called") is not False:
            raise RetrievalError("llm_boundary_violation", "查询编码未确认关闭 LLM")
        vector = result["vector"]
        rows = self.store.search_semantic(
            vector,
            feed_id=feed_id,
            source_id=source_id,
            published_after=published_after,
            published_before=published_before,
            use_snapshots=snapshot_complete,
        )
        dense_order = sorted(rows, key=lambda row: (-row["semantic_score"], row["news_id"]))
        dense_ranks = {row["news_id"]: rank for rank, row in enumerate(dense_order, start=1)}
        terms = list(dict.fromkeys(result.get("terms", [])))
        compact_query = "".join(query.split()).casefold()
        if len(compact_query) >= 4:
            terms.append(compact_query)
        lexical_scores = {}
        for row in rows:
            title = row["title"].casefold()
            content = row["content"].casefold()
            lexical_scores[row["news_id"]] = sum(
                (3 if term in title else 0) + (1 if term in content else 0)
                for term in terms
            )
        lexical_order = sorted(
            [row for row in rows if lexical_scores[row["news_id"]] > 0],
            key=lambda row: (-lexical_scores[row["news_id"]], -row["semantic_score"], row["news_id"]),
        )
        lexical_ranks = {row["news_id"]: rank for rank, row in enumerate(lexical_order, start=1)}
        fused = {
            row["news_id"]: 1 / (60 + dense_ranks[row["news_id"]]) + (
                1 / (60 + lexical_ranks[row["news_id"]]) if row["news_id"] in lexical_ranks else 0
            )
            for row in rows
        }
        fused_order = sorted(rows, key=lambda row: (-fused[row["news_id"]], -row["semantic_score"], row["news_id"]))
        hits = []
        for row in fused_order[:top_k]:
            hits.append({
                "news_id": row["news_id"],
                "title": row["title"],
                "original_url": row["canonical_url"],
                "source_id": row["source_id"],
                "feed_id": row["feed_id"],
                "published_at": row["published_at"],
                "score": fused[row["news_id"]],
                "semantic_score": row["semantic_score"],
                "lexical_score": lexical_scores[row["news_id"]],
                "recall_sources": "vector+lexical" if row["news_id"] in lexical_ranks else "vector",
                "excerpt": row["content"],
                "content_scope": row["record_json"]["content_scope"],
                "model_name": status["model_name"],
                "snapshot_record": row.get("snapshot_record"),
            })
        limitations = [
            "向量距离由 PostgreSQL pgvector 实际计算，词法和 RRF 只用于候选排序。",
            "score 是 RRF 排名分，不是概率；semantic_score 是 pgvector 余弦相似度。",
        ]
        if not status["current"]:
            limitations.append(
                f"新闻清单已有更新，本次绑定最后成功的 pgvector 快照 {status['manifest_hash']}，不代表最新采集。"
            )
        if not lexical_order:
            limitations.append("本次没有精确词法命中，结果仅为语义近邻，不能作为精确事实证据。")
        return RetrievalResponse(
            status="available" if hits else "missing",
            query=query,
            hits=hits,
            manifest_hash=status["manifest_hash"],
            model_name=status["model_name"],
            retrieval_method="hybrid_rrf",
            lexical_hit_count=len(lexical_order),
            vector_candidate_count=len(rows),
            snapshot_current=status["current"],
            snapshot_created_at=status.get("created_at"),
            limitations=limitations,
        )

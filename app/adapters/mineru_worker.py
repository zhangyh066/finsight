import json
import sys


def main() -> int:
    try:
        request = json.load(sys.stdin)
        query = str(request["query"]).strip()
        top_k = int(request.get("top_k", 5))
        if not query or not 1 <= top_k <= 20:
            raise ValueError("query 不能为空，top_k 必须在 1 到 20 之间")

        from rag.chunking import best_excerpt
        from rag.config import RAGConfig
        from rag.qa import QAPipeline
        from rag.retrieval import HybridRetriever
        from rag.store import ChunkIndex

        config = RAGConfig.from_env()
        if not (config.model_dir / "config.json").is_file():
            raise FileNotFoundError("本地 BGE 模型不存在；Adapter 禁止自动下载")
        index = ChunkIndex(config).load()
        retriever = HybridRetriever(index, config)
        result = QAPipeline(retriever).ask(query, top_k=top_k, with_llm=False)
        if result.answer is not None:
            raise RuntimeError("离线检索意外返回了 LLM 答案")

        documents = []
        for hit in result.hits:
            chunk = hit.chunk
            documents.append({
                "doc_name": chunk.doc_name,
                "heading": chunk.heading,
                "excerpt": best_excerpt(chunk.text, query, 500),
                "index": chunk.index,
                "chunk_id": hit.chunk_id,
                "retrieval_score": hit.score,
                "recall_sources": hit.sources,
                "quality": (chunk.meta or {}).get("quality"),
            })
        print(json.dumps({
            "status": "available" if documents else "missing",
            "documents": documents,
            "index": {
                "backend": index.embedder.name,
                "n_chunks": len(index.chunks),
                "index_dir": str(config.index_dir),
            },
            "llm_called": False,
            "latency_ms": result.latency_ms,
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({
            "error": f"{type(exc).__name__}: {exc}",
        }, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())

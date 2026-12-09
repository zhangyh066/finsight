import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np


class EmbeddingWorker:
    def __init__(self, embedder=None, tokenizer=None):
        self.embedder = embedder
        self.tokenizer = tokenizer

    @staticmethod
    def _root(request) -> Path:
        allowed = Path(request["allowed_root"]).resolve()
        return allowed / "finsight_news_index"

    @staticmethod
    def _manifest(value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value or ""):
            raise ValueError("invalid_manifest")
        return value

    @staticmethod
    def _pointer(root: Path) -> Path:
        return root / "current.json"

    def _load_version(self, root: Path, manifest: str):
        directory = root / self._manifest(manifest)
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        if meta.get("manifest_hash") != manifest or meta.get("llm_called") is not False:
            raise ValueError("index_metadata_invalid")
        documents = [
            json.loads(line)
            for line in (directory / "documents.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        with np.load(directory / "vectors.npz", allow_pickle=False) as vectors:
            matrix = vectors["matrix"]
            news_ids = vectors["news_ids"].tolist()
        if len(documents) != len(news_ids) or matrix.shape[0] != len(documents):
            raise ValueError("index_count_mismatch")
        if [document["news_id"] for document in documents] != news_ids:
            raise ValueError("index_id_mismatch")
        if meta.get("n_documents") != len(documents) or meta.get("dimensions") != matrix.shape[1]:
            raise ValueError("index_dimension_mismatch")
        return meta, documents, matrix

    def _load_embedder(self):
        if self.embedder is None:
            from rag.config import RAGConfig
            from rag.embedding import BgeEmbedder

            config = RAGConfig.from_env()
            if not (config.model_dir / "config.json").is_file():
                raise FileNotFoundError("本地 BGE 模型不存在；禁止自动下载")
            self.embedder = BgeEmbedder(config.model_dir, config.model_name)
        return self.embedder

    def build(self, request) -> dict:
        root = self._root(request)
        manifest = self._manifest(request["manifest_hash"])
        pointer = self._pointer(root)
        if pointer.is_file():
            current = json.loads(pointer.read_text(encoding="utf-8"))
            if current.get("version") == manifest:
                _, documents, matrix = self._load_version(root, manifest)
                meta = json.loads((root / manifest / "meta.json").read_text(encoding="utf-8"))
                return {
                    "status": "already_current",
                    "n_documents": len(documents),
                    "dimensions": matrix.shape[1],
                    "manifest_hash": manifest,
                    "model_name": meta["model_name"],
                    "device": "cpu",
                    "llm_called": False,
                }
        documents = [document for document in request["documents"] if document.get("text", "").strip()]
        if not documents:
            raise ValueError("no_indexable_documents")
        model_name = request.get("model_name") or "BAAI/bge-small-zh-v1.5"
        if self.embedder is None:
            self._load_embedder()
        contexts = [f"{document['title']}\n{document['text']}" for document in documents]
        matrix = np.asarray(self.embedder.encode(contexts), dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[0] != len(documents):
            raise ValueError("embedding_shape_invalid")
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0] = 1
        matrix = matrix / norms
        news_ids = np.array([document["news_id"] for document in documents])
        directory = root / manifest
        directory.mkdir(parents=True, exist_ok=True)
        suffix = f"tmp-{os.getpid()}"
        documents_path = directory / f"documents.jsonl.{suffix}"
        vectors_path = directory / f"vectors.npz.{suffix}"
        meta_path = directory / f"meta.json.{suffix}"
        try:
            documents_path.write_text(
                "".join(json.dumps(document, ensure_ascii=False) + "\n" for document in documents),
                encoding="utf-8",
            )
            with vectors_path.open("wb") as handle:
                np.savez(handle, matrix=matrix, news_ids=news_ids)
            meta = {
                "manifest_hash": manifest,
                "n_documents": len(documents),
                "skipped_documents": len(request["documents"]) - len(documents),
                "dimensions": int(matrix.shape[1]),
                "model_name": model_name,
                "device": "cpu",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "llm_called": False,
            }
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(documents_path, directory / "documents.jsonl")
            os.replace(vectors_path, directory / "vectors.npz")
            os.replace(meta_path, directory / "meta.json")
            self._load_version(root, manifest)
            pointer_tmp = root / f"current.json.{suffix}"
            pointer_tmp.write_text(json.dumps({"version": manifest}), encoding="utf-8")
            os.replace(pointer_tmp, pointer)
        finally:
            for path in (documents_path, vectors_path, meta_path):
                path.unlink(missing_ok=True)
        return {
            "status": "available",
            "n_documents": len(documents),
            "skipped_documents": len(request["documents"]) - len(documents),
            "dimensions": int(matrix.shape[1]),
            "manifest_hash": manifest,
            "model_name": model_name,
            "device": "cpu",
            "llm_called": False,
        }

    @staticmethod
    def _time(value):
        if not value:
            return None
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    def search(self, request) -> dict:
        root = self._root(request)
        pointer = self._pointer(root)
        if not pointer.is_file():
            raise ValueError("index_missing")
        current = json.loads(pointer.read_text(encoding="utf-8"))
        manifest = self._manifest(current.get("version", ""))
        expected = self._manifest(request["expected_manifest_hash"])
        if manifest != expected and request.get("require_current"):
            raise ValueError("index_stale")
        meta, documents, matrix = self._load_version(root, manifest)
        query = str(request.get("query", "")).strip()
        if not query or len(query) > 1000:
            raise ValueError("invalid_query")
        top_k = int(request.get("top_k", 5))
        if not 1 <= top_k <= 20:
            raise ValueError("invalid_top_k")
        selected = []
        for index, document in enumerate(documents):
            if request.get("feed_id") and document["feed_id"] != request["feed_id"]:
                continue
            if request.get("source_id") and document["source_id"] != request["source_id"]:
                continue
            published = self._time(document.get("published_at"))
            after = self._time(request.get("published_after"))
            before = self._time(request.get("published_before"))
            if after and (published is None or published < after):
                continue
            if before and (published is None or published > before):
                continue
            selected.append(index)
        if self.embedder is None:
            self._load_embedder()
        vector = np.asarray(self.embedder.encode([query])[0], dtype=np.float32)
        norm = np.linalg.norm(vector)
        if norm == 0:
            raise ValueError("empty_query_embedding")
        vector = vector / norm
        scores = matrix @ vector
        dense_order = sorted(selected, key=lambda index: (-float(scores[index]), documents[index]["news_id"]))
        dense_ranks = {index: rank for rank, index in enumerate(dense_order, start=1)}
        if self.tokenizer is None:
            from rag.text import tokenize
            self.tokenizer = tokenize
        terms = list(dict.fromkeys(self.tokenizer(query)))
        compact_query = "".join(query.split()).casefold()
        if len(compact_query) >= 4:
            terms.append(compact_query)
        lexical_scores = {}
        for index in selected:
            document = documents[index]
            title = document["title"].casefold()
            content = document["text"].casefold()
            lexical_scores[index] = sum(
                (3 if term in title else 0) + (1 if term in content else 0)
                for term in terms
            )
        lexical_order = sorted(
            [index for index in selected if lexical_scores[index] > 0],
            key=lambda index: (-lexical_scores[index], -float(scores[index]), documents[index]["news_id"]),
        )
        lexical_ranks = {index: rank for rank, index in enumerate(lexical_order, start=1)}
        fused_scores = {
            index: 1 / (60 + dense_ranks[index]) + (
                1 / (60 + lexical_ranks[index]) if index in lexical_ranks else 0
            )
            for index in selected
        }
        fused_order = sorted(
            selected,
            key=lambda index: (-fused_scores[index], -float(scores[index]), documents[index]["news_id"]),
        )
        hits = []
        for index in fused_order[:top_k]:
            document = documents[index]
            hits.append({
                "news_id": document["news_id"],
                "title": document["title"],
                "original_url": document["canonical_url"],
                "source_id": document["source_id"],
                "feed_id": document["feed_id"],
                "published_at": document.get("published_at"),
                "score": float(fused_scores[index]),
                "semantic_score": float(scores[index]),
                "lexical_score": float(lexical_scores[index]),
                "recall_sources": "+".join([
                    name for name, present in (("vector", True), ("lexical", index in lexical_ranks)) if present
                ]),
                "excerpt": document["text"],
                "content_scope": document["content_scope"],
                "model_name": meta["model_name"],
                "snapshot_record": document.get("snapshot_record"),
            })
        return {
            "status": "available" if hits else "missing",
            "query": query,
            "hits": hits,
            "manifest_hash": manifest,
            "model_name": meta["model_name"],
            "retrieval_method": "hybrid_rrf",
            "lexical_hit_count": len(lexical_order),
            "vector_candidate_count": len(selected),
            "snapshot_current": manifest == expected,
            "snapshot_created_at": meta.get("created_at"),
            "llm_called": False,
        }

    def analyze_query(self, request) -> dict:
        query = str(request.get("query", "")).strip()
        if not query or len(query) > 1000:
            raise ValueError("invalid_query")
        if self.embedder is None:
            self._load_embedder()
        if self.tokenizer is None:
            from rag.text import tokenize
            self.tokenizer = tokenize
        vector = np.asarray(self.embedder.encode([query])[0], dtype=np.float32)
        norm = np.linalg.norm(vector)
        if norm == 0:
            raise ValueError("empty_query_embedding")
        vector = vector / norm
        return {
            "vector": vector.tolist(),
            "terms": list(dict.fromkeys(self.tokenizer(query))),
            "model_name": "BAAI/bge-small-zh-v1.5",
            "llm_called": False,
        }

    def handle(self, request) -> dict:
        action = request.get("action")
        if action == "build":
            return self.build(request)
        if action == "search":
            return self.search(request)
        if action == "analyze_query":
            return self.analyze_query(request)
        raise ValueError("unsupported_action")


def main():
    try:
        request = json.load(sys.stdin)
        result = EmbeddingWorker().handle(request)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())

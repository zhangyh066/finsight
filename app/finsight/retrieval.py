import hashlib
import json
import os
import subprocess
import threading
from pathlib import Path

from app.finsight.models import RetrievalResponse, RetrievalStatus


class RetrievalError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class BgeNewsRetrieval:
    def __init__(self, mineru_root: Path, python_path: Path, allowed_root: Path, timeout=300):
        self.mineru_root = Path(mineru_root)
        self.python_path = Path(python_path)
        self.allowed_root = Path(allowed_root)
        self.index_root = self.allowed_root / "finsight_news_index"
        self.timeout = timeout
        self.worker_path = Path(__file__).with_name("embedding_worker.py")
        self._lock = threading.RLock()

    @staticmethod
    def manifest(records) -> str:
        identity = sorted((record.news_id, record.content_hash) for record in records)
        payload = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _run(self, payload: dict) -> dict:
        if not self.python_path.is_file():
            raise RetrievalError("python_missing", "MinerU 独立 Python 环境不存在")
        env = os.environ.copy()
        env.update({
            "PYTHONPATH": str(self.mineru_root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "CUDA_VISIBLE_DEVICES": "",
        })
        for key in list(env):
            if key.startswith("RAG_LLM_") or key in {"OPENAI_API_KEY", "LANGCHAIN_TRACING_V2"}:
                env.pop(key, None)
        try:
            process = subprocess.run(
                [str(self.python_path), "-u", str(self.worker_path)],
                cwd=self.mineru_root,
                env=env,
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RetrievalError("timeout", "BGE 子进程超时") from exc
        except OSError as exc:
            raise RetrievalError("subprocess_failed", "无法启动 BGE 子进程") from exc
        try:
            result = json.loads(process.stdout.strip())
        except ValueError as exc:
            detail = (process.stderr or process.stdout)[-500:].strip()
            raise RetrievalError("invalid_response", f"BGE 子进程响应无效：{detail}") from exc
        if process.returncode != 0 or "error" in result:
            message = result.get("error", "BGE 处理失败")
            code = message.split(":", 1)[-1].strip() if ":" in message else message
            if code in {"index_stale", "index_missing", "invalid_query", "invalid_top_k"}:
                raise RetrievalError(code, message)
            raise RetrievalError("worker_failed", message)
        if result.get("llm_called") is not False:
            raise RetrievalError("llm_boundary_violation", "BGE 子进程未确认关闭 LLM")
        return result

    def build(self, records) -> dict:
        documents = [{
            "news_id": record.news_id,
            "title": record.title,
            "text": record.content,
            "canonical_url": record.canonical_url,
            "source_id": record.source_id,
            "feed_id": record.feed_id,
            "published_at": record.published_at.isoformat() if record.published_at else None,
            "content_scope": record.content_scope,
        } for record in records]
        payload = {
            "action": "build",
            "allowed_root": str(self.allowed_root),
            "manifest_hash": self.manifest(records),
            "documents": documents,
        }
        with self._lock:
            return self._run(payload)

    def status(self, records) -> RetrievalStatus:
        expected = self.manifest(records)
        pointer = self.index_root / "current.json"
        if not pointer.is_file():
            return RetrievalStatus(
                status="missing",
                limitations=["尚未构建 FinSight 新闻向量索引，不使用 MinerU 学术索引替代。"],
            )
        try:
            current = json.loads(pointer.read_text(encoding="utf-8"))
            manifest = current["version"]
            directory = self.index_root / manifest
            if not all((directory / name).is_file() for name in ("meta.json", "documents.jsonl", "vectors.npz")):
                raise ValueError("index_incomplete")
            meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
            if meta.get("llm_called") is not False:
                raise ValueError("llm_boundary_violation")
            current_match = manifest == expected
            return RetrievalStatus(
                status="available" if current_match else "stale",
                n_documents=meta["n_documents"],
                manifest_hash=manifest,
                model_name=meta["model_name"],
                dimensions=meta["dimensions"],
                current=current_match,
                limitations=[
                    "索引仅覆盖构建时的 FinSight 新闻，不是 MinerU 学术索引或全网新闻。",
                    "BGE 在独立 CPU 子进程中运行，不调用 LLM。",
                ] if current_match else ["新闻清单已变化，旧索引禁止用于正式检索，请重新构建。"],
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return RetrievalStatus(
                status="error",
                limitations=[f"索引元数据不可读：{type(exc).__name__}"],
            )

    def search(self, records, query, top_k=5, feed_id=None, source_id=None,
               published_after=None, published_before=None) -> RetrievalResponse:
        payload = {
            "action": "search",
            "allowed_root": str(self.allowed_root),
            "expected_manifest_hash": self.manifest(records),
            "query": query,
            "top_k": top_k,
            "feed_id": feed_id,
            "source_id": source_id,
            "published_after": published_after.isoformat() if published_after else None,
            "published_before": published_before.isoformat() if published_before else None,
        }
        with self._lock:
            result = self._run(payload)
        limitations = [
            "语义相似和词法命中只用于候选检索，不证明事实相关、同一事件或因果关系。",
            "结果来自当前 FinSight 新闻索引和 feed 摘要，不代表全网覆盖。",
            "score 是 RRF 排名分，不是概率；semantic_score 是 BGE 余弦相似度。",
        ]
        if result.get("lexical_hit_count") == 0:
            limitations.append("本次没有精确词法命中，结果仅为语义近邻，不能作为精确事实证据。")
        return RetrievalResponse(
            **{key: value for key, value in result.items() if key != "llm_called"},
            limitations=limitations,
        )

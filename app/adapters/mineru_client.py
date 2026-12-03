import json
import os
import subprocess
from pathlib import Path
from typing import Any

from app.adapters.errors import AdapterError


class MinerUAdapter:
    def __init__(self, root: Path, python_path: Path, timeout: float = 120):
        self.root = root
        self.python_path = python_path
        self.timeout = timeout
        self.worker_path = Path(__file__).with_name("mineru_worker.py")

    def search(self, query: str, top_k: int = 5) -> dict[str, Any]:
        if not query.strip():
            raise AdapterError("MinerU", "empty_query", "检索问题不能为空")
        if not 1 <= top_k <= 20:
            raise AdapterError("MinerU", "invalid_top_k", "top_k 必须在 1 到 20 之间")
        if not self.python_path.is_file():
            raise AdapterError("MinerU", "python_missing", "MinerU 独立 Python 环境不存在")

        env = os.environ.copy()
        env.update({
            "PYTHONPATH": str(self.root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_DATASETS_OFFLINE": "1",
            "TOKENIZERS_PARALLELISM": "false",
            "RAG_EMBED_BACKEND": "bge",
        })
        for key in list(env):
            if key.startswith("RAG_LLM_") or key in {"OPENAI_API_KEY", "LANGCHAIN_TRACING_V2"}:
                env.pop(key, None)

        try:
            process = subprocess.run(
                [str(self.python_path), "-u", str(self.worker_path)],
                cwd=self.root,
                env=env,
                input=json.dumps({"query": query, "top_k": top_k}, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdapterError("MinerU", "timeout", "MinerU 离线检索超时") from exc
        except OSError as exc:
            raise AdapterError("MinerU", "subprocess_failed", "无法启动 MinerU 子进程") from exc

        try:
            payload = json.loads(process.stdout.strip())
        except ValueError as exc:
            detail = (process.stderr or process.stdout)[-500:].strip()
            raise AdapterError("MinerU", "invalid_response", f"MinerU 返回了无效响应：{detail}") from exc
        if process.returncode != 0 or "error" in payload:
            raise AdapterError("MinerU", "search_failed", payload.get("error", "MinerU 检索失败"))
        if payload.get("llm_called") is not False:
            raise AdapterError("MinerU", "llm_boundary_violation", "MinerU 未确认关闭 LLM")
        return payload

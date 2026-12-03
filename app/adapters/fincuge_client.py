import threading
from typing import Any

import httpx

from app.adapters.errors import AdapterError


class FinCUGEAdapter:
    TASKS = {"emotion", "newscat", "entity"}

    def __init__(
        self,
        base_url: str,
        timeout: float = 60,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport
        self._inference_lock = threading.RLock()

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=self.transport,
            trust_env=False,
        )

    def health(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                response = client.get("/api/health")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError("FinCUGE", "unavailable", f"FinCUGE 不可用：{type(exc).__name__}") from exc
        if payload.get("ok") is not True:
            raise AdapterError("FinCUGE", "model_not_ready", "FinCUGE 模型尚未就绪")
        return payload

    def infer(self, task: str, text: str, event_type: str = "无") -> dict[str, Any]:
        if task not in self.TASKS:
            raise AdapterError("FinCUGE", "unsupported_task", "不支持的 FinCUGE 任务")
        if not text.strip():
            raise AdapterError("FinCUGE", "empty_text", "分析文本不能为空")
        payload: dict[str, str] = {"text": text}
        if task == "entity":
            payload["event"] = event_type
        try:
            with self._inference_lock:
                with self._client() as client:
                    response = client.post(f"/api/{task}", json=payload)
                    response.raise_for_status()
                    result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError("FinCUGE", "inference_failed", f"FinCUGE {task} 推理失败：{type(exc).__name__}") from exc
        if result.get("status") != "completed" or result.get("task") != task:
            raise AdapterError("FinCUGE", "inference_incomplete", f"FinCUGE {task} 未完成有效推理")
        return result

    def analyze(self, text: str, event_type: str = "无") -> dict[str, Any]:
        with self._inference_lock:
            emotion = self.infer("emotion", text)
            newscat = self.infer("newscat", text)
            entity = self.infer("entity", text, event_type=event_type)
        return {"emotion": emotion, "newscat": newscat, "entity": entity}

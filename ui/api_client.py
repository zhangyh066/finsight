import os
from typing import Any

import httpx


API_BASE_URL = os.getenv("FIP_API_BASE_URL", "http://127.0.0.1:8100")


class APIClientError(RuntimeError):
    pass


def request(method: str, path: str, timeout: float = 30, **kwargs) -> dict[str, Any]:
    try:
        with httpx.Client(base_url=API_BASE_URL, timeout=timeout, trust_env=False) as client:
            response = client.request(method, path, **kwargs)
    except httpx.HTTPError as exc:
        raise APIClientError(f"平台 API 不可用：{type(exc).__name__}") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise APIClientError(f"平台 API 返回了非 JSON 响应（HTTP {response.status_code}）") from exc
    if response.status_code >= 400:
        errors = payload.get("errors") if isinstance(payload, dict) else None
        if errors:
            message = "；".join(f"{item.get('source')}: {item.get('message')}" for item in errors)
        else:
            message = payload.get("detail", str(payload)) if isinstance(payload, dict) else str(payload)
        raise APIClientError(f"HTTP {response.status_code}：{message}")
    return payload

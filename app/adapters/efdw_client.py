from typing import Any

import httpx

from app.adapters.errors import AdapterError


class EFDWAdapter:
    def __init__(
        self,
        base_url: str,
        timeout: float = 10,
        transport: httpx.BaseTransport | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=self.transport,
            trust_env=False,
        )

    @staticmethod
    def _raise_for_status(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        code = "not_found" if response.status_code == 404 else "upstream_http_error"
        raise AdapterError("EFDW", code, f"EFDW 返回 HTTP {response.status_code}")

    def get_stats(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                response = client.get("/api/stats")
                self._raise_for_status(response)
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError("EFDW", "unavailable", f"EFDW 查询失败：{type(exc).__name__}") from exc

    def resolve_name(self, name: str) -> dict[str, Any]:
        try:
            with self._client() as client:
                response = client.post("/api/resolve", json={"names": [name]})
                self._raise_for_status(response)
                results = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError("EFDW", "unavailable", f"EFDW 消歧失败：{type(exc).__name__}") from exc
        if not isinstance(results, list) or len(results) != 1:
            raise AdapterError("EFDW", "invalid_response", "EFDW 消歧响应格式不正确")
        return results[0]

    def get_company(self, stock_code: str) -> dict[str, Any]:
        if len(stock_code) != 6 or not stock_code.isdigit():
            raise AdapterError("EFDW", "invalid_stock_code", "股票代码必须是六位数字")
        try:
            with self._client() as client:
                response = client.get(f"/api/company/{stock_code}")
                self._raise_for_status(response)
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise AdapterError("EFDW", "unavailable", f"EFDW 公司查询失败：{type(exc).__name__}") from exc

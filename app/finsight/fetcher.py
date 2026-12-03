from dataclasses import dataclass

import httpx

from app.finsight.models import SourceConfig


class FeedFetchError(RuntimeError):
    pass


@dataclass(frozen=True)
class FetchResult:
    content: bytes
    http_status: int


class HttpxFeedFetcher:
    def __init__(self, timeout: float = 30, max_bytes: int = 12_000_000, transport=None):
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.transport = transport

    def fetch(self, source: SourceConfig) -> FetchResult:
        if not source.enabled:
            raise FeedFetchError("来源未启用")
        headers = {
            "User-Agent": "FinSight/0.1 (RSS reader; local research)",
            "Accept": "application/rss+xml, application/xml, text/xml, application/atom+xml, */*;q=0.1",
        }
        try:
            with httpx.Client(
                timeout=self.timeout,
                transport=self.transport,
                trust_env=False,
                follow_redirects=False,
                headers=headers,
            ) as client:
                with client.stream("GET", str(source.feed_url)) as response:
                    if 300 <= response.status_code < 400:
                        raise FeedFetchError("来源发生重定向；安全策略要求核查后显式配置目标地址")
                    response.raise_for_status()
                    chunks = []
                    size = 0
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > self.max_bytes:
                            raise FeedFetchError(f"feed 超过 {self.max_bytes} 字节限制")
                        chunks.append(chunk)
                    content = b"".join(chunks)
        except FeedFetchError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            raise FeedFetchError(f"feed 获取失败：{type(exc).__name__}") from exc
        if not content.strip():
            raise FeedFetchError("feed 响应为空")
        return FetchResult(content=content, http_status=response.status_code)

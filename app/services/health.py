import json
import time

import httpx

from app.config import Settings, settings
from app.schemas import DataStatus, HealthResponse, ServiceHealth


def _http_health(name: str, url: str, timeout: float) -> ServiceHealth:
    started = time.perf_counter()
    try:
        response = httpx.get(url, timeout=timeout, trust_env=False)
        response.raise_for_status()
        payload = response.json()
        latency_ms = round((time.perf_counter() - started) * 1000)
        if name == "fincuge" and payload.get("ok") is not True:
            return ServiceHealth(
                status=DataStatus.error,
                detail="FinCUGE 已响应，但模型尚未就绪",
                latency_ms=latency_ms,
            )
        return ServiceHealth(
            status=DataStatus.available,
            detail="HTTP 服务可用",
            latency_ms=latency_ms,
            metadata=payload if isinstance(payload, dict) else {},
        )
    except (httpx.HTTPError, ValueError) as exc:
        return ServiceHealth(
            status=DataStatus.error,
            detail=f"{name} 不可用：{type(exc).__name__}",
            latency_ms=round((time.perf_counter() - started) * 1000),
        )


def _mineru_health(config: Settings) -> ServiceHealth:
    started = time.perf_counter()
    meta_path = config.mineru_index_dir / "meta.json"
    required = [
        config.mineru_python,
        config.mineru_index_dir / "chunks.jsonl",
        config.mineru_index_dir / "vectors.npz",
        meta_path,
    ]
    missing = [path.name for path in required if not path.is_file()]
    if missing:
        return ServiceHealth(
            status=DataStatus.missing,
            detail=f"MinerU 离线运行文件缺失：{', '.join(missing)}",
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
    try:
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return ServiceHealth(
            status=DataStatus.error,
            detail=f"MinerU 索引元数据不可读：{type(exc).__name__}",
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
    return ServiceHealth(
        status=DataStatus.available,
        detail="离线索引文件与独立 Python 环境就绪；检索时才加载索引",
        latency_ms=round((time.perf_counter() - started) * 1000),
        metadata={
            "backend": metadata.get("backend"),
            "model": metadata.get("model"),
            "n_chunks": metadata.get("n_chunks"),
            "created_at": metadata.get("created_at"),
            "llm_enabled": False,
        },
    )


def check_health(config: Settings = settings) -> HealthResponse:
    dependencies = {
        "efdw": _http_health(
            "efdw", f"{config.efdw_base_url}/api/stats", config.health_timeout_seconds
        ),
        "fincuge": _http_health(
            "fincuge", f"{config.fincuge_base_url}/api/health", config.health_timeout_seconds
        ),
        "mineru": _mineru_health(config),
    }
    all_available = all(item.status == DataStatus.available for item in dependencies.values())
    return HealthResponse(
        status=DataStatus.available if all_available else DataStatus.partial,
        platform=ServiceHealth(status=DataStatus.available, detail="平台 API 可用"),
        dependencies=dependencies,
    )

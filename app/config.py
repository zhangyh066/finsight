import os
from dataclasses import dataclass
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    app_name: str = "Financial Intelligence Platform"
    app_version: str = "0.1.0"
    efdw_base_url: str = os.getenv("FIP_EFDW_BASE_URL", "http://127.0.0.1:8000")
    fincuge_base_url: str = os.getenv("FIP_FINCUGE_BASE_URL", "http://127.0.0.1:7860")
    mineru_root: Path = Path(os.getenv("FIP_MINERU_ROOT", str(ROOT_DIR.parent / "mineru")))
    data_dir: Path = Path(os.getenv("FIP_DATA_DIR", str(ROOT_DIR / "data")))
    news_store_backend: str = os.getenv("FIP_NEWS_STORE", "sqlite")
    http_timeout_seconds: float = float(os.getenv("FIP_HTTP_TIMEOUT_SECONDS", "10"))
    health_timeout_seconds: float = float(os.getenv("FIP_HEALTH_TIMEOUT_SECONDS", "3"))
    fincuge_timeout_seconds: float = float(os.getenv("FIP_FINCUGE_TIMEOUT_SECONDS", "120"))
    fincuge_base_rewrite_enabled: bool = os.getenv("FIP_FINCUGE_BASE_REWRITE_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
    mineru_timeout_seconds: float = float(os.getenv("FIP_MINERU_TIMEOUT_SECONDS", "120"))
    finsight_http_timeout_seconds: float = float(os.getenv("FIP_FINSIGHT_HTTP_TIMEOUT_SECONDS", "30"))
    finsight_retrieval_timeout_seconds: float = float(os.getenv("FIP_FINSIGHT_RETRIEVAL_TIMEOUT_SECONDS", "300"))
    finsight_retrieval_backend: str = os.getenv("FIP_FINSIGHT_RETRIEVAL_BACKEND", "file")
    finsight_pg_dsn: str = os.getenv("FIP_FINSIGHT_PG_DSN", "postgresql://postgres@127.0.0.1:5433/finsight")
    finsight_schedule_enabled: bool = os.getenv("FIP_FINSIGHT_SCHEDULE_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    finsight_collect_interval_minutes: int = int(os.getenv("FIP_FINSIGHT_COLLECT_INTERVAL_MINUTES", "60"))
    finsight_scheduler_store: str = os.getenv("FIP_FINSIGHT_SCHEDULER_STORE", "sqlite")
    finsight_briefing_store: str = os.getenv("FIP_FINSIGHT_BRIEFING_STORE", "sqlite")
    finsight_agent_store: str = os.getenv("FIP_FINSIGHT_AGENT_STORE", "sqlite")
    finsight_topic_store: str = os.getenv("FIP_FINSIGHT_TOPIC_STORE", "sqlite")
    llm_enabled: bool = os.getenv("FIP_LLM_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    deepseek_base_url: str = os.getenv("FIP_DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    deepseek_model: str = os.getenv("FIP_DEEPSEEK_MODEL", "deepseek-4.1-flash")
    deepseek_api_key: str | None = os.getenv("FIP_DEEPSEEK_API_KEY")
    deepseek_timeout_seconds: float = float(os.getenv("FIP_DEEPSEEK_TIMEOUT_SECONDS", "30"))
    deepseek_max_calls: int = int(os.getenv("FIP_DEEPSEEK_MAX_CALLS", "1"))

    @property
    def news_db_path(self) -> Path:
        return self.data_dir / "platform.db"

    @property
    def finsight_db_path(self) -> Path:
        return self.data_dir / "finsight.db"

    @property
    def mineru_python(self) -> Path:
        relative_python = "Scripts/python.exe" if os.name == "nt" else "bin/python"
        return self.mineru_root / ".venv" / relative_python

    @property
    def mineru_index_dir(self) -> Path:
        return self.mineru_root / "data" / "rag_index"


settings = Settings()

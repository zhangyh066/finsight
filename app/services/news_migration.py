import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

from app.adapters.errors import AdapterError
from app.adapters.sqlite_news_store import SQLiteNewsStore
from app.schemas import (
    AccessBasis,
    ContentRights,
    NewsRecord,
    SourceIndependence,
    SourceType,
    VerificationStatus,
)


VERIFIED_CATL_URL = "https://www.catl.com/news/9654.html"


@dataclass(frozen=True)
class MigrationResult:
    status: str
    source_hash: str
    source_records: int
    migrated_records: int
    skipped_records: int
    database_records: int
    backup_path: str | None

    def as_dict(self) -> dict:
        return asdict(self)


def _source_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _read_records(content: bytes) -> list[NewsRecord]:
    records = []
    try:
        lines = content.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise AdapterError("NewsMigration", "invalid_encoding", "旧新闻文件必须使用 UTF-8") from exc
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            records.append(NewsRecord.model_validate(json.loads(line)))
        except ValueError as exc:
            raise AdapterError(
                "NewsMigration",
                "invalid_source_record",
                f"旧新闻文件第 {line_number} 行无法解析",
            ) from exc
    if not records:
        raise AdapterError("NewsMigration", "empty_source", "旧新闻文件没有可迁移记录")
    return records


def _migrate_metadata(record: NewsRecord) -> NewsRecord:
    article = record.article
    original_url = str(article.original_url or article.url)
    hostname = (urlparse(original_url).hostname or "").lower()
    is_catl_official = hostname in {"catl.com", "www.catl.com"}
    is_verified_catl_record = original_url == VERIFIED_CATL_URL
    updated = article.model_copy(update={
        "source_name": article.source_name or article.source,
        "publisher": article.publisher or article.source,
        "source_type": SourceType.company_official if is_catl_official else article.source_type,
        "original_url": original_url,
        "collected_at": article.collected_at or article.retrieved_at,
        "access_basis": AccessBasis.official_public if is_catl_official else AccessBasis.user_supplied,
        "content_rights": ContentRights.unknown,
        "source_independence": (
            SourceIndependence.self_disclosure if is_verified_catl_record else SourceIndependence.unknown
        ),
        "verification_status": (
            VerificationStatus.original_checked if is_verified_catl_record else VerificationStatus.unverified
        ),
        "verification_notes": (
            "第二阶段已人工打开并核对宁德时代官方原始页面；仅表示原文已核对，不推断全文使用授权。"
            if is_verified_catl_record else "旧 JSONL 迁移：尚未补充人工核查依据。"
        ),
        "source_group_id": "source_group:catl_official" if is_verified_catl_record else None,
    })
    return record.model_copy(update={"article": updated})


def _backup(source: Path, content: bytes, source_hash: str) -> Path:
    backup_dir = source.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"news-v2-{source_hash[:12]}.jsonl"
    if backup.exists():
        if _source_hash(backup.read_bytes()) != source_hash:
            raise AdapterError("NewsMigration", "backup_conflict", "迁移备份路径已存在不同内容")
        return backup
    try:
        shutil.copy2(source, backup)
    except OSError as exc:
        raise AdapterError("NewsMigration", "backup_failed", "无法创建旧新闻文件备份") from exc
    if _source_hash(backup.read_bytes()) != source_hash:
        raise AdapterError("NewsMigration", "backup_verification_failed", "迁移备份哈希校验失败")
    return backup


def migrate_jsonl(source: Path, store: SQLiteNewsStore) -> MigrationResult:
    try:
        content = source.read_bytes()
    except OSError as exc:
        raise AdapterError("NewsMigration", "source_unavailable", "无法读取旧新闻 JSONL 文件") from exc
    source_hash = _source_hash(content)
    existing = store.migration_status(source_hash)
    if existing:
        return MigrationResult(
            status="already_current",
            source_hash=source_hash,
            source_records=existing["source_records"],
            migrated_records=existing["migrated_records"],
            skipped_records=existing["skipped_records"],
            database_records=store.counts()["materials"],
            backup_path=None,
        )
    records = [_migrate_metadata(record) for record in _read_records(content)]
    backup = _backup(source, content, source_hash)
    if _source_hash(source.read_bytes()) != source_hash:
        raise AdapterError("NewsMigration", "source_changed", "迁移期间源文件发生变化，已取消")
    result = store.import_legacy(records, source_hash)
    return MigrationResult(
        status=str(result["status"]),
        source_hash=source_hash,
        source_records=int(result["source_records"]),
        migrated_records=int(result["migrated_records"]),
        skipped_records=int(result["skipped_records"]),
        database_records=int(result["database_records"]),
        backup_path=str(backup),
    )

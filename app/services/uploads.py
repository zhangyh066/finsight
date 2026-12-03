import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from fastapi import UploadFile

from app.adapters.errors import AdapterError


ALLOWED_SUFFIXES = {".txt", ".md", ".markdown"}
MAX_UPLOAD_BYTES = 200000
MAX_TEXT_CHARACTERS = 50000


@dataclass
class StagedUpload:
    directory: Path
    text: str
    byte_count: int

    def cleanup(self) -> None:
        shutil.rmtree(self.directory, ignore_errors=True)


class SecureUploadService:
    def __init__(self, upload_root: Path):
        self.upload_root = upload_root.resolve()

    async def stage(self, upload: UploadFile) -> StagedUpload:
        suffix = Path(upload.filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise AdapterError("SecureUpload", "invalid_file_type", "仅支持 TXT 或 Markdown 文件")
        directory = self.upload_root / uuid4().hex
        try:
            directory.mkdir(parents=True, exist_ok=False)
            resolved_directory = directory.resolve()
            if not resolved_directory.is_relative_to(self.upload_root):
                raise AdapterError("SecureUpload", "unsafe_path", "上传隔离路径不合法")
            payload_path = resolved_directory / "payload.bin"
            byte_count = 0
            with os.fdopen(os.open(
                payload_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                0o600,
            ), "wb") as target:
                while chunk := await upload.read(65536):
                    byte_count += len(chunk)
                    if byte_count > MAX_UPLOAD_BYTES:
                        raise AdapterError(
                            "SecureUpload",
                            "file_too_large",
                            "上传文件不能超过 200,000 字节",
                        )
                    target.write(chunk)
            try:
                text = payload_path.read_text(encoding="utf-8-sig")
            except UnicodeDecodeError as exc:
                raise AdapterError("SecureUpload", "invalid_encoding", "文件必须使用 UTF-8 编码") from exc
            if len(text) > MAX_TEXT_CHARACTERS:
                raise AdapterError("SecureUpload", "text_too_large", "新闻正文不能超过 50,000 字符")
            if not text.strip():
                raise AdapterError("SecureUpload", "empty_file", "上传文件正文不能为空")
            return StagedUpload(directory=resolved_directory, text=text, byte_count=byte_count)
        except AdapterError:
            shutil.rmtree(directory, ignore_errors=True)
            raise
        except OSError as exc:
            shutil.rmtree(directory, ignore_errors=True)
            raise AdapterError("SecureUpload", "upload_failed", "无法安全保存或解析上传文件") from exc

    async def read_text(self, upload: UploadFile) -> str:
        staged = await self.stage(upload)
        try:
            return staged.text
        finally:
            staged.cleanup()

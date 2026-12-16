"""上传文件流式校验器：边读边计数与 SHA-256，落临时文件后做类型/内容校验。

- 扩展名与声明 MIME 先于落盘校验（非法类型不写磁盘）；
- 按块流式读取并累计字节数，超过 max_bytes 立即中止并清理临时文件（不信任 Content-Length）；
- 内容校验委托 domain.file_rules.detect_file_type（魔数 / OFD 容器根 OFD.xml / 空文件）；
- 任一失败都会清理临时文件，成功返回的 ValidatedFile 由调用方在 finally 中 cleanup()。
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import anyio

from app.domain.errors import DomainError, ErrorCode
from app.domain.file_rules import (
    detect_file_type,
    extract_extension,
    validate_declared_mime,
)

DEFAULT_CHUNK_SIZE = 1024 * 1024


class UploadLike(Protocol):
    """与 Starlette UploadFile 兼容的最小接口。"""

    filename: str | None
    content_type: str | None

    async def read(self, size: int = ...) -> bytes: ...


@dataclass(frozen=True, slots=True)
class ValidatedFile:
    temp_path: Path
    original_filename: str
    file_ext: str
    mime_type: str
    file_size: int
    sha256: str

    def cleanup(self) -> None:
        """删除临时文件（幂等）。"""
        self.temp_path.unlink(missing_ok=True)


def sanitize_filename(filename: str | None, file_ext: str) -> str:
    """仅取最后一个 / 或 \\ 之后的部分，去除控制字符，截断至 255 字符，空则回退 unnamed.<ext>。"""
    base = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ord(ch) >= 32 and ord(ch) != 127).strip()
    base = base[:255]
    if not base:
        return f"unnamed.{file_ext}"
    return base


async def stream_to_temp_and_validate(
    upload: UploadLike,
    max_bytes: int,
    *,
    temp_dir: Path | None = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
) -> ValidatedFile:
    filename = upload.filename or ""
    declared_mime = upload.content_type

    # 先校验扩展名与声明 MIME，非法类型不必写入磁盘
    ext = extract_extension(filename)
    validate_declared_mime(ext, declared_mime)

    fd, raw_path = tempfile.mkstemp(
        prefix="ica-upload-",
        suffix=f".{ext}" if ext else ".upload",
        dir=str(temp_dir) if temp_dir is not None else None,
    )
    os.close(fd)
    temp_path = Path(raw_path)

    hasher = hashlib.sha256()
    size = 0
    try:
        with temp_path.open("wb") as fh:
            while True:
                chunk = await upload.read(chunk_size)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise DomainError(
                        ErrorCode.FILE_TOO_LARGE,
                        "文件超过大小上限",
                        errors=[{"field": "files", "message": "文件超过大小上限"}],
                    )
                hasher.update(chunk)
                # 磁盘写入放入线程池，避免阻塞事件循环
                await anyio.to_thread.run_sync(fh.write, chunk)

        detected = await anyio.to_thread.run_sync(
            detect_file_type, temp_path, filename, declared_mime
        )
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise

    return ValidatedFile(
        temp_path=temp_path,
        original_filename=sanitize_filename(filename, detected.file_ext),
        file_ext=detected.file_ext,
        mime_type=detected.mime_type,
        file_size=size,
        sha256=hasher.hexdigest(),
    )

"""合同文件格式白名单与内容识别规则（Spec 7.5）。

扩展名白名单：pdf / ofd / jpg / jpeg / png；
声明 MIME 必须为规范值或 application/octet-stream；
以魔数/容器结构校验内容，伪造扩展名一律拒绝。
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.domain.errors import DomainError, ErrorCode

ALLOWED_EXTENSIONS: frozenset[str] = frozenset({"pdf", "ofd", "jpg", "jpeg", "png"})

CANONICAL_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "ofd": "application/ofd",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
}

GENERIC_MIME = "application/octet-stream"

_MAGIC_PREFIX: dict[str, bytes] = {
    "pdf": b"%PDF-",
    "png": b"\x89PNG\r\n\x1a\n",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
}
_OFD_ZIP_MAGIC = b"PK\x03\x04"


@dataclass(frozen=True)
class DetectedFile:
    file_ext: str
    mime_type: str


def extract_extension(filename: str) -> str:
    """取文件名扩展名（小写、不含点）；兼容 / 与 \\ 路径分隔符。"""
    basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    if "." not in basename:
        return ""
    return basename.rsplit(".", 1)[-1].strip().lower()


def normalize_declared_mime(declared_mime: str | None) -> str:
    """声明 MIME 归一化：缺失视为 application/octet-stream，去参数并小写。"""
    if not declared_mime or not declared_mime.strip():
        return GENERIC_MIME
    return declared_mime.split(";", 1)[0].strip().lower() or GENERIC_MIME


def validate_declared_mime(file_ext: str, declared_mime: str | None) -> str:
    """校验扩展名与声明 MIME；不合法抛 DomainError(FILE_TYPE_NOT_ALLOWED)。"""
    ext = file_ext.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DomainError(
            ErrorCode.FILE_TYPE_NOT_ALLOWED,
            "仅支持 PDF、OFD、JPG、PNG 格式",
            errors=[{"field": "files", "message": f"不支持的文件扩展名：{ext or '无扩展名'}"}],
        )
    normalized = normalize_declared_mime(declared_mime)
    if normalized not in {CANONICAL_MIME[ext], GENERIC_MIME}:
        raise DomainError(
            ErrorCode.FILE_TYPE_NOT_ALLOWED,
            "文件类型与扩展名不匹配",
            errors=[{"field": "files", "message": "文件类型不在允许范围内"}],
        )
    return normalized


def _matches_magic(ext: str, head: bytes) -> bool:
    expected = _MAGIC_PREFIX.get(ext)
    if expected is None:
        return False
    return head.startswith(expected)


def _is_ofd_container(path: Path, head: bytes) -> bool:
    """OFD 为 ZIP 容器，要求 PK\\x03\\x04 头且根目录含 OFD.xml（不区分大小写）。"""
    if not head.startswith(_OFD_ZIP_MAGIC):
        return False
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
    except (zipfile.BadZipFile, OSError):
        return False
    return any("/" not in name and "\\" not in name and name.lower() == "ofd.xml" for name in names)


def detect_file_type(
    temp_path: Path,
    filename: str,
    declared_mime: str | None,
) -> DetectedFile:
    """按扩展名 → 声明 MIME → 空文件 → 内容魔数 的顺序校验，返回检测结果。"""
    ext = extract_extension(filename)
    validate_declared_mime(ext, declared_mime)

    if temp_path.stat().st_size == 0:
        raise DomainError(
            ErrorCode.FILE_EMPTY,
            "文件内容为空",
            errors=[{"field": "files", "message": f"文件内容为空：{filename}"}],
        )

    with temp_path.open("rb") as fh:
        head = fh.read(16)

    if ext == "ofd":
        valid = _is_ofd_container(temp_path, head)
    else:
        valid = _matches_magic(ext, head)

    if not valid:
        raise DomainError(
            ErrorCode.FILE_CONTENT_MISMATCH,
            "文件内容与扩展名不符",
            errors=[{"field": "files", "message": f"文件内容与扩展名 .{ext} 不符：{filename}"}],
        )

    return DetectedFile(file_ext=ext, mime_type=CANONICAL_MIME[ext])

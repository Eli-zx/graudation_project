"""文件规则单元测试：扩展名/声明 MIME 白名单、魔数、OFD 容器结构、空文件。"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from app.domain.errors import DomainError, ErrorCode
from app.domain.file_rules import (
    ALLOWED_EXTENSIONS,
    DetectedFile,
    detect_file_type,
    extract_extension,
    validate_declared_mime,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 16


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _write_zip(tmp_path: Path, name: str, entries: dict[str, bytes]) -> Path:
    path = tmp_path / name
    with zipfile.ZipFile(path, "w") as archive:
        for entry_name, content in entries.items():
            archive.writestr(entry_name, content)
    return path


def test_allowed_extensions_exact() -> None:
    assert ALLOWED_EXTENSIONS == frozenset({"pdf", "ofd", "jpg", "jpeg", "png"})


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("contract.pdf", "pdf"),
        ("A.PDF", "pdf"),
        ("dir/sub/scan.jpeg", "jpeg"),
        (r"C:\tmp\x\batch\form.ofd", "ofd"),
        ("photo.JPG", "jpg"),
        ("noext", ""),
        ("trailing.", ""),
    ],
)
def test_extract_extension(filename: str, expected: str) -> None:
    assert extract_extension(filename) == expected


@pytest.mark.parametrize(
    ("filename", "data", "declared", "expected_ext", "expected_mime"),
    [
        ("contract.pdf", PDF_BYTES, "application/pdf", "pdf", "application/pdf"),
        ("contract.pdf", PDF_BYTES, "application/octet-stream", "pdf", "application/pdf"),
        ("contract.pdf", PDF_BYTES, None, "pdf", "application/pdf"),
        ("scan.png", PNG_BYTES, "image/png", "png", "image/png"),
        ("scan.png", PNG_BYTES, "image/png; charset=binary", "png", "image/png"),
        ("photo.jpg", JPG_BYTES, "image/jpeg", "jpg", "image/jpeg"),
        ("photo.JPEG", JPG_BYTES, None, "jpeg", "image/jpeg"),
    ],
)
def test_detect_common_formats(
    tmp_path: Path,
    filename: str,
    data: bytes,
    declared: str | None,
    expected_ext: str,
    expected_mime: str,
) -> None:
    path = _write(tmp_path, "upload.bin", data)

    assert detect_file_type(path, filename, declared) == DetectedFile(
        file_ext=expected_ext, mime_type=expected_mime
    )


def test_detect_ofd_valid(tmp_path: Path) -> None:
    path = _write_zip(tmp_path, "upload.bin", {"OFD.xml": b"<ofd/>", "Doc_0/Pages/a.xml": b"<p/>"})

    result = detect_file_type(path, "contract.ofd", "application/ofd")

    assert result == DetectedFile(file_ext="ofd", mime_type="application/ofd")


def test_detect_ofd_root_name_case_insensitive(tmp_path: Path) -> None:
    path = _write_zip(tmp_path, "upload.bin", {"ofd.xml": b"<ofd/>"})

    assert detect_file_type(path, "contract.ofd", None).file_ext == "ofd"


def test_ofd_zip_without_root_ofd_xml_rejected(tmp_path: Path) -> None:
    path = _write_zip(tmp_path, "upload.bin", {"readme.txt": b"hello"})

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, "contract.ofd", "application/ofd")

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH


def test_ofd_with_nested_only_ofd_xml_rejected(tmp_path: Path) -> None:
    path = _write_zip(tmp_path, "upload.bin", {"sub/OFD.xml": b"<ofd/>"})

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, "contract.ofd", None)

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH


def test_ofd_non_zip_content_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "upload.bin", PDF_BYTES)

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, "contract.ofd", None)

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH


@pytest.mark.parametrize(
    ("filename", "data"),
    [
        ("contract.pdf", PNG_BYTES),  # 伪造扩展名：PDF 实为 PNG
        ("scan.png", JPG_BYTES),
        ("photo.jpg", PDF_BYTES),
        ("empty-header.pdf", b"%PDF"),
        ("image.png", b"GIF89a" + b"\x00" * 16),
    ],
)
def test_content_mismatch_rejected(tmp_path: Path, filename: str, data: bytes) -> None:
    path = _write(tmp_path, "upload.bin", data)

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, filename, None)

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH
    assert exc_info.value.http_status == 422


def test_empty_file_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "empty.pdf", b"")

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, "empty.pdf", "application/pdf")

    assert exc_info.value.code == ErrorCode.FILE_EMPTY
    assert exc_info.value.http_status == 422


@pytest.mark.parametrize(
    ("filename", "declared"),
    [
        ("contract.exe", "application/octet-stream"),
        ("contract.docx", "application/pdf"),
        ("noext", None),
        ("contract.pdf", "image/png"),  # 声明 MIME 与扩展名不匹配
        ("contract.pdf", "text/html"),
        ("contract.ofd", "application/zip"),
        ("scan.png", "image/jpeg"),
    ],
)
def test_disallowed_type_or_mime_rejected(
    tmp_path: Path, filename: str, declared: str | None
) -> None:
    path = _write(tmp_path, "upload.bin", PDF_BYTES)

    with pytest.raises(DomainError) as exc_info:
        detect_file_type(path, filename, declared)

    assert exc_info.value.code == ErrorCode.FILE_TYPE_NOT_ALLOWED
    assert exc_info.value.http_status == 422


def test_validate_declared_mime_normalizes() -> None:
    assert validate_declared_mime("PDF", " Application/PDF ; charset=x") == "application/pdf"
    assert validate_declared_mime("ofd", "") == "application/octet-stream"

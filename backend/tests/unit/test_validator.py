"""上传文件流式校验器单元测试：流式计数/哈希、超限中止、类型内容校验、文件名清洗、清理。"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import pytest

from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.files.validator import (
    ValidatedFile,
    sanitize_filename,
    stream_to_temp_and_validate,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 16


def _ofd_bytes(*, with_root_ofd_xml: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        if with_root_ofd_xml:
            archive.writestr("OFD.xml", b"<ofd/>")
        else:
            archive.writestr("readme.txt", b"not an ofd")
        archive.writestr("Doc_0/Pages/a.xml", b"<p/>")
    return buffer.getvalue()


class FakeUpload:
    def __init__(
        self,
        data: bytes,
        filename: str = "contract.pdf",
        content_type: str | None = "application/pdf",
        max_read_size: int | None = None,
    ) -> None:
        self._buffer = io.BytesIO(data)
        self._max_read_size = max_read_size
        self.filename = filename
        self.content_type = content_type

    async def read(self, size: int = -1) -> bytes:
        if self._max_read_size is not None:
            size = self._max_read_size if size < 0 else min(size, self._max_read_size)
        return self._buffer.read(size)


async def test_valid_pdf_streamed_to_temp_with_sha256_and_cleanup(tmp_path: Path) -> None:
    upload = FakeUpload(PDF_BYTES, filename="contract.pdf", content_type="application/pdf")

    validated = await stream_to_temp_and_validate(
        upload, max_bytes=1024 * 1024, temp_dir=tmp_path
    )

    assert isinstance(validated, ValidatedFile)
    assert validated.temp_path.exists()
    assert validated.temp_path.read_bytes() == PDF_BYTES
    assert validated.original_filename == "contract.pdf"
    assert validated.file_ext == "pdf"
    assert validated.mime_type == "application/pdf"
    assert validated.file_size == len(PDF_BYTES)
    assert validated.sha256 == hashlib.sha256(PDF_BYTES).hexdigest()

    validated.cleanup()
    assert not validated.temp_path.exists()
    validated.cleanup()  # 幂等


@pytest.mark.parametrize(
    ("filename", "data", "declared", "expected_ext", "expected_mime"),
    [
        ("scan.png", PNG_BYTES, "image/png", "png", "image/png"),
        ("photo.jpg", JPG_BYTES, "image/jpeg", "jpg", "image/jpeg"),
        ("contract.ofd", _ofd_bytes(), "application/ofd", "ofd", "application/ofd"),
    ],
)
async def test_other_valid_formats(
    tmp_path: Path,
    filename: str,
    data: bytes,
    declared: str,
    expected_ext: str,
    expected_mime: str,
) -> None:
    validated = await stream_to_temp_and_validate(
        FakeUpload(data, filename=filename, content_type=declared),
        max_bytes=1024 * 1024,
        temp_dir=tmp_path,
    )
    try:
        assert validated.file_ext == expected_ext
        assert validated.mime_type == expected_mime
        assert validated.file_size == len(data)
    finally:
        validated.cleanup()


async def test_chunked_small_reads_preserve_content_and_hash(tmp_path: Path) -> None:
    data = PDF_BYTES * 10
    upload = FakeUpload(
        data, filename="chunked.pdf", content_type="application/pdf", max_read_size=3
    )

    validated = await stream_to_temp_and_validate(
        upload, max_bytes=1024 * 1024, temp_dir=tmp_path, chunk_size=1024
    )
    try:
        assert validated.temp_path.read_bytes() == data
        assert validated.sha256 == hashlib.sha256(data).hexdigest()
        assert validated.file_size == len(data)
    finally:
        validated.cleanup()


async def test_oversize_stream_aborts_and_cleans_temp(tmp_path: Path) -> None:
    big = PDF_BYTES + b"x" * 100
    upload = FakeUpload(big, filename="big.pdf", content_type="application/pdf")

    with pytest.raises(DomainError) as exc_info:
        await stream_to_temp_and_validate(upload, max_bytes=20, temp_dir=tmp_path)

    assert exc_info.value.code == ErrorCode.FILE_TOO_LARGE
    assert exc_info.value.http_status == 413
    assert list(tmp_path.iterdir()) == []


async def test_exact_max_bytes_allowed(tmp_path: Path) -> None:
    validated = await stream_to_temp_and_validate(
        FakeUpload(PDF_BYTES, filename="exact.pdf", content_type="application/pdf"),
        max_bytes=len(PDF_BYTES),
        temp_dir=tmp_path,
    )
    try:
        assert validated.file_size == len(PDF_BYTES)
    finally:
        validated.cleanup()


async def test_empty_file_rejected_and_cleaned(tmp_path: Path) -> None:
    with pytest.raises(DomainError) as exc_info:
        await stream_to_temp_and_validate(
            FakeUpload(b"", filename="empty.pdf", content_type="application/pdf"),
            max_bytes=1024,
            temp_dir=tmp_path,
        )

    assert exc_info.value.code == ErrorCode.FILE_EMPTY
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("filename", "data", "declared"),
    [
        ("fake.pdf", PNG_BYTES, "application/pdf"),  # 伪造扩展名
        ("fake.ofd", _ofd_bytes(with_root_ofd_xml=False), "application/ofd"),
        ("fake.ofd", PDF_BYTES, "application/ofd"),
        ("fake.jpg", PNG_BYTES, "image/jpeg"),
    ],
)
async def test_content_mismatch_rejected_and_cleaned(
    tmp_path: Path, filename: str, data: bytes, declared: str
) -> None:
    with pytest.raises(DomainError) as exc_info:
        await stream_to_temp_and_validate(
            FakeUpload(data, filename=filename, content_type=declared),
            max_bytes=1024 * 1024,
            temp_dir=tmp_path,
        )

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("filename", "declared"),
    [
        ("evil.exe", "application/octet-stream"),
        ("contract.docx", "application/pdf"),
        ("contract.pdf", "image/png"),
        ("noext", None),
    ],
)
async def test_disallowed_type_rejected_before_disk_write(
    tmp_path: Path, filename: str, declared: str | None
) -> None:
    with pytest.raises(DomainError) as exc_info:
        await stream_to_temp_and_validate(
            FakeUpload(PDF_BYTES, filename=filename, content_type=declared),
            max_bytes=1024 * 1024,
            temp_dir=tmp_path,
        )

    assert exc_info.value.code == ErrorCode.FILE_TYPE_NOT_ALLOWED
    assert list(tmp_path.iterdir()) == []


async def test_stream_path_sanitizes_original_filename(tmp_path: Path) -> None:
    validated = await stream_to_temp_and_validate(
        FakeUpload(
            PDF_BYTES,
            filename="C:\\Users\\x\\..\\合同\x00正式.pdf",
            content_type="application/pdf",
        ),
        max_bytes=1024 * 1024,
        temp_dir=tmp_path,
    )
    try:
        assert validated.original_filename == "合同正式.pdf"
    finally:
        validated.cleanup()


@pytest.mark.parametrize(
    ("raw", "ext", "expected"),
    [
        ("../../evil.pdf", "pdf", "evil.pdf"),
        (r"C:\tmp\x\b.ofd", "ofd", "b.ofd"),
        ("bad\x00name\x1f.pdf", "pdf", "badname.pdf"),
        ("  spaced.pdf  ", "pdf", "spaced.pdf"),
        ("", "pdf", "unnamed.pdf"),
        (None, "jpg", "unnamed.jpg"),
        ("   ", "png", "unnamed.png"),
        ("/", "pdf", "unnamed.pdf"),
    ],
)
def test_sanitize_filename(raw: str | None, ext: str, expected: str) -> None:
    assert sanitize_filename(raw, ext) == expected


def test_sanitize_filename_truncates_to_255_chars() -> None:
    long_name = "a" * 300 + ".pdf"

    result = sanitize_filename(long_name, "pdf")

    assert len(result) == 255
    assert result == ("a" * 300 + ".pdf")[:255]

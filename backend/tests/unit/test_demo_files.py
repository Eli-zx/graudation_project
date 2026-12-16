"""演示档案文件生成单元测试。"""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from app.domain.file_rules import CANONICAL_MIME, detect_file_type
from app.infrastructure.demo.files import (
    FileRenderContext,
    generate_file_bytes,
    load_sample_ofd,
)

_DATA_DIR = Path(__file__).resolve().parents[2] / "app" / "demo_data"


def _context(
    *,
    ref: str = "ARC-000001",
    policy_number: str = "MED20261217001234",
    contract_name: str = "医疗险保险合同",
    category: str = "main_contract",
) -> FileRenderContext:
    return FileRenderContext(
        archive_ref=ref,
        policy_number=policy_number,
        contract_name=contract_name,
        category=category,
        registered_at=datetime(2026, 12, 17, 3, 30),
    )


def test_pdf_bytes_are_valid_pdf() -> None:
    data = generate_file_bytes("pdf", _context())
    assert data.startswith(b"%PDF-")
    assert data.rstrip().endswith(b"%%EOF")
    assert 500 < len(data) < 200_000


@pytest.mark.parametrize("ext", ["jpg", "jpeg"])
def test_jpeg_images_are_valid(ext: str) -> None:
    data = generate_file_bytes(ext, _context(category="image"))
    assert data.startswith(b"\xff\xd8\xff")
    image = Image.open(io.BytesIO(data))
    assert image.format == "JPEG"
    assert image.size == (640, 480)


def test_png_image_is_valid() -> None:
    data = generate_file_bytes("png", _context(category="image"))
    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    image = Image.open(io.BytesIO(data))
    assert image.format == "PNG"
    assert image.size == (640, 480)


def test_ofd_uses_bundled_sample() -> None:
    data = generate_file_bytes("ofd", _context())
    assert data.startswith(b"PK\x03\x04")
    assert data == load_sample_ofd()
    assert data == (_DATA_DIR / "sample.ofd").read_bytes()


@pytest.mark.parametrize("ext", ["pdf", "ofd", "jpg", "jpeg", "png"])
def test_generated_files_pass_domain_detection(tmp_path: Path, ext: str) -> None:
    category = "image" if ext in {"jpg", "jpeg", "png"} else "main_contract"
    data = generate_file_bytes(ext, _context(category=category))
    target = tmp_path / f"contract.{ext}"
    target.write_bytes(data)

    detected = detect_file_type(target, f"合同.{ext}", CANONICAL_MIME[ext])

    assert detected.file_ext == ext
    assert detected.mime_type == CANONICAL_MIME[ext]


def test_generated_bytes_vary_with_context() -> None:
    first = generate_file_bytes("pdf", _context(ref="ARC-000001"))
    second = generate_file_bytes(
        "pdf", _context(ref="ARC-000002", policy_number="CI20261217009999")
    )
    image_first = generate_file_bytes("png", _context(ref="ARC-000001", category="image"))
    image_second = generate_file_bytes("png", _context(ref="ARC-000002", category="image"))

    assert first != second
    assert image_first != image_second


def test_unknown_extension_rejected() -> None:
    with pytest.raises(ValueError):
        generate_file_bytes("docx", _context())
    with pytest.raises(ValueError):
        generate_file_bytes("gif", _context())

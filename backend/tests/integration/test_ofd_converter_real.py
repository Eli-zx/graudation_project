"""真实 easyofd 转换冒烟测试（使用 tests/fixtures/sample.ofd，标记 ofd_real）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.domain.ofd import OfdConverterError
from app.infrastructure.ofd.converter import EasyOfdConverter

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "sample.ofd"


@pytest.mark.ofd_real
async def test_real_easyofd_converts_sample_ofd_to_pdf(tmp_path: Path) -> None:
    data = FIXTURE.read_bytes()
    assert data[:4] == b"PK\x03\x04"
    assert len(data) > 1000

    src = tmp_path / "sample.ofd"
    src.write_bytes(data)
    converter = EasyOfdConverter()

    pdf = await converter.to_pdf(src)

    assert pdf.startswith(b"%PDF-")
    assert len(pdf) > 100
    assert pdf.rstrip().endswith(b"%%EOF")


@pytest.mark.ofd_real
def test_real_converter_rejects_invalid_ofd_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = tmp_path / "bad.ofd"
    bad.write_bytes(b"not a zip file")
    # easyofd 解析失败时会在当前目录遗留 {pid}_{uuid}.ofd，测试切换到临时目录隔离
    monkeypatch.chdir(tmp_path)

    with pytest.raises(OfdConverterError):
        EasyOfdConverter().to_pdf_sync(bad)


@pytest.mark.ofd_real
async def test_conversion_semaphore_allows_concurrent_conversions(
    tmp_path: Path,
) -> None:
    import asyncio

    converter = EasyOfdConverter()
    srcs = []
    for index in range(3):
        src = tmp_path / f"sample-{index}.ofd"
        src.write_bytes(FIXTURE.read_bytes())
        srcs.append(src)

    results = await asyncio.gather(*(converter.to_pdf(src) for src in srcs))

    assert all(result.startswith(b"%PDF-") for result in results)

"""MinioStorage 真实 MinIO 测试桶契约测试（需要 docker compose 的 MinIO 已启动）。

连接凭证从仓库根目录 `.env` 读取（不入库），桶固定使用 `insurance-archive-test`，
所有对象使用唯一 key 并在 finally 中清理，不影响开发桶。
"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from dotenv import dotenv_values

from app.domain.errors import InfrastructureError
from app.infrastructure.storage.minio_storage import MinioStorage

_REPO_ROOT = Path(__file__).resolve().parents[3]
TEST_BUCKET = "insurance-archive-test"


@pytest.fixture
def storage() -> MinioStorage:
    env = dotenv_values(_REPO_ROOT / ".env")
    if not env.get("MINIO_ENDPOINT"):
        pytest.fail("缺少仓库根目录 .env 的 MinIO 配置，无法运行 MinIO 契约测试")
    return MinioStorage(
        endpoint=str(env["MINIO_ENDPOINT"]),
        access_key=str(env["MINIO_ROOT_USER"]),
        secret_key=str(env["MINIO_ROOT_PASSWORD"]),
        bucket=TEST_BUCKET,
        secure=False,
    )


async def test_ensure_bucket_is_idempotent(storage: MinioStorage) -> None:
    await storage.ensure_bucket()
    await storage.ensure_bucket()

    assert storage.bucket == TEST_BUCKET


async def test_upload_download_chunks_exists_remove(
    storage: MinioStorage, tmp_path: Path
) -> None:
    await storage.ensure_bucket()
    object_key = f"contracts/2026/01/t12-{uuid4().hex}"
    data = (b"%PDF-1.4\n" + bytes(range(256))) * 64
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    destination = tmp_path / "downloaded.pdf"
    try:
        assert await storage.object_exists(object_key) is False

        await storage.upload_file(object_key, source, "application/pdf")
        assert await storage.object_exists(object_key) is True

        await storage.download_to_file(object_key, destination)
        assert destination.read_bytes() == data

        chunks = [chunk async for chunk in storage.iter_chunks(object_key, chunk_size=1024)]
        assert b"".join(chunks) == data
        assert all(len(chunk) <= 1024 for chunk in chunks)
        assert len(chunks) == (len(data) + 1023) // 1024

        await storage.remove_object(object_key)
        assert await storage.object_exists(object_key) is False
        # S3 语义：删除不存在的对象不报错
        await storage.remove_object(object_key)
    finally:
        if await storage.object_exists(object_key):
            await storage.remove_object(object_key)


async def test_missing_object_raises_infrastructure_error(
    storage: MinioStorage, tmp_path: Path
) -> None:
    await storage.ensure_bucket()
    missing_key = f"contracts/2026/01/missing-{uuid4().hex}"

    with pytest.raises(InfrastructureError):
        await storage.download_to_file(missing_key, tmp_path / "none.bin")

    with pytest.raises(InfrastructureError):
        async for _ in storage.iter_chunks(missing_key):
            pass

    assert await storage.object_exists(missing_key) is False


async def test_larger_object_roundtrip(storage: MinioStorage, tmp_path: Path) -> None:
    await storage.ensure_bucket()
    object_key = f"previews/t12-{uuid4().hex}.pdf"
    data = (b"0123456789abcdef" * 65536) + b"tail"  # ~1MB
    source = tmp_path / "large.pdf"
    source.write_bytes(data)
    destination = tmp_path / "large-out.pdf"
    try:
        await storage.upload_file(object_key, source, "application/pdf")
        await storage.download_to_file(object_key, destination)
        assert destination.read_bytes() == data

        total = 0
        async for chunk in storage.iter_chunks(object_key, chunk_size=65536):
            assert len(chunk) <= 65536
            total += len(chunk)
        assert total == len(data)
    finally:
        await storage.remove_object(object_key)

"""MinIO 对象存储适配器（实现 domain.storage.Storage）。

minio 官方 SDK 为同步阻塞实现：所有 SDK 调用经 anyio.to_thread.run_sync
放入线程池，事件循环不执行阻塞 IO；失败包装为 InfrastructureError（内部细节不外泄）。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import anyio
from minio import Minio
from minio.error import MinioException, S3Error

from app.domain.errors import InfrastructureError

_MISSING_OBJECT_CODES = frozenset({"NoSuchKey", "NoSuchObject"})


class MinioStorage:
    def __init__(
        self,
        *,
        endpoint: str,
        access_key: str,
        secret_key: str,
        bucket: str,
        secure: bool = False,
    ) -> None:
        self._client = Minio(
            endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        self._bucket = bucket

    @property
    def bucket(self) -> str:
        return self._bucket

    async def ensure_bucket(self) -> None:
        """幂等确保桶存在（私有桶，不配置匿名读策略）。"""

        def _ensure() -> None:
            if not self._client.bucket_exists(self._bucket):
                self._client.make_bucket(self._bucket)

        try:
            await anyio.to_thread.run_sync(_ensure)
        except (MinioException, OSError, ValueError) as exc:
            raise InfrastructureError("对象存储初始化失败") from exc

    async def upload_file(
        self, object_key: str, file_path: Path, content_type: str
    ) -> None:
        def _upload() -> None:
            self._client.fput_object(
                self._bucket,
                object_key,
                str(file_path),
                content_type=content_type,
            )

        try:
            await anyio.to_thread.run_sync(_upload)
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象存储上传失败") from exc

    async def download_to_file(self, object_key: str, dest_path: Path) -> None:
        def _download() -> None:
            self._client.fget_object(self._bucket, object_key, str(dest_path))

        try:
            await anyio.to_thread.run_sync(_download)
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象存储下载失败") from exc

    async def iter_chunks(
        self, object_key: str, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        try:
            response = await anyio.to_thread.run_sync(
                self._client.get_object, self._bucket, object_key
            )
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象读取失败") from exc

        try:
            while True:
                chunk = await anyio.to_thread.run_sync(response.read, chunk_size)
                if not chunk:
                    break
                yield chunk
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象读取失败") from exc
        finally:
            await anyio.to_thread.run_sync(response.close)
            await anyio.to_thread.run_sync(response.release_conn)

    async def remove_object(self, object_key: str) -> None:
        try:
            await anyio.to_thread.run_sync(
                self._client.remove_object, self._bucket, object_key
            )
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象删除失败") from exc

    def _stat_exists_sync(self, object_key: str) -> bool:
        try:
            self._client.stat_object(self._bucket, object_key)
            return True
        except S3Error as exc:
            if exc.code in _MISSING_OBJECT_CODES:
                return False
            raise

    async def object_exists(self, object_key: str) -> bool:
        try:
            return await anyio.to_thread.run_sync(self._stat_exists_sync, object_key)
        except (MinioException, OSError) as exc:
            raise InfrastructureError("对象状态查询失败") from exc

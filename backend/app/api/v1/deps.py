"""接口层依赖：对象存储实例装配（集成测试可用 dependency_overrides 注入 FakeStorage）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.core.deps import AppSettings
from app.domain.ofd import OfdConverter
from app.domain.storage import Storage
from app.infrastructure.ofd.converter import EasyOfdConverter
from app.infrastructure.storage.minio_storage import MinioStorage


def get_storage(settings: AppSettings) -> Storage:
    return MinioStorage(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_root_user,
        secret_key=settings.minio_root_password,
        bucket=settings.minio_bucket,
        secure=settings.minio_secure,
    )


def get_ofd_converter() -> OfdConverter:
    return EasyOfdConverter()


StorageDep = Annotated[Storage, Depends(get_storage)]
OfdConverterDep = Annotated[OfdConverter, Depends(get_ofd_converter)]

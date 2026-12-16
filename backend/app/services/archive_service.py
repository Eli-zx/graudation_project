"""合同档案上传应用服务：多文件上传流水线（全部成功或全部失败）。

流程（Spec 7.5）：
1. 校验保单存在、元数据数量与内容；
2. 所有文件流式落临时文件并做类型/内容校验（任一失败整批拒绝，不上传任何对象）；
3. 逐个上传 MinIO 对象（contracts/{UTC yyyy}/{mm}/{uuid4}）；
4. 单事务写入 N 条合同档案（待归档）+ N 条状态流转记录（register）+ 每条 upload 审计并提交；
5. 上传失败或 DB 写入/提交失败时删除本次已上传对象（补偿），finally 清理全部临时文件。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.domain.entities import ContractArchive
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResourceType,
    AuditResult,
    FileCategory,
    StatusAction,
)
from app.domain.errors import DomainError, ErrorCode
from app.domain.repositories import (
    ArchiveRepository,
    AuditRepository,
    PolicyRepository,
    StatusLogRepository,
)
from app.domain.storage import Storage
from app.infrastructure.db.base import utcnow
from app.infrastructure.files.validator import (
    UploadLike,
    ValidatedFile,
    stream_to_temp_and_validate,
)

MAX_FILES_PER_UPLOAD = 10


@dataclass(frozen=True, slots=True)
class ArchiveUploadSpec:
    contract_name: str
    category: FileCategory
    remark: str | None = None


async def _compensate_storage(storage: Storage, object_keys: Sequence[str]) -> None:
    """逆序删除本次已上传对象；单个删除失败只记日志，不掩盖原始异常。"""
    for object_key in reversed(list(object_keys)):
        try:
            await storage.remove_object(object_key)
        except Exception as exc:
            logger.opt(exception=exc).error(
                "上传补偿删除对象失败 object_key={}", object_key
            )


def _validate_specs(specs: Sequence[ArchiveUploadSpec]) -> list[ArchiveUploadSpec]:
    cleaned: list[ArchiveUploadSpec] = []
    for spec in specs:
        name = spec.contract_name.strip()
        if not 1 <= len(name) <= 200:
            message = "合同名称长度须为 1~200 个字符"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "metadata", "message": message}],
            )
        if not isinstance(spec.category, FileCategory):
            message = "文件类别不合法"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "metadata", "message": message}],
            )
        if spec.remark is not None and len(spec.remark) > 500:
            message = "备注长度不能超过 500 个字符"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "metadata", "message": message}],
            )
        cleaned.append(
            ArchiveUploadSpec(
                contract_name=name, category=spec.category, remark=spec.remark
            )
        )
    return cleaned


async def upload_archives(
    session: AsyncSession,
    *,
    policy_id: int,
    specs: Sequence[ArchiveUploadSpec],
    uploads: Sequence[UploadLike],
    actor: Actor,
    policy_repo: PolicyRepository,
    archive_repo: ArchiveRepository,
    status_log_repo: StatusLogRepository,
    audit_repo: AuditRepository,
    storage: Storage,
    max_bytes: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> list[ContractArchive]:
    policy = await policy_repo.get_by_id(policy_id)
    if policy is None:
        raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")

    if len(specs) != len(uploads):
        message = "上传文件数量与元数据数量不一致"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "metadata", "message": message}],
        )
    if not 1 <= len(specs) <= MAX_FILES_PER_UPLOAD:
        message = f"单次上传文件数量须为 1~{MAX_FILES_PER_UPLOAD} 个"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "files", "message": message}],
        )
    clean_specs = _validate_specs(specs)

    validated_files: list[ValidatedFile] = []
    uploaded_keys: list[str] = []
    try:
        # 第一步：全部文件校验通过后才上传（任一失败抛错，前面临时文件在 finally 清理）
        for upload in uploads:
            validated_files.append(
                await stream_to_temp_and_validate(upload, max_bytes)
            )

        now: datetime = utcnow()
        prefix = f"contracts/{now:%Y}/{now:%m}"
        try:
            for validated in validated_files:
                object_key = f"{prefix}/{uuid4().hex}"
                await storage.upload_file(
                    object_key, validated.temp_path, validated.mime_type
                )
                uploaded_keys.append(object_key)

            archives: list[ContractArchive] = []
            for validated, spec, object_key in zip(
                validated_files, clean_specs, uploaded_keys, strict=True
            ):
                archive = await archive_repo.create(
                    policy_id=policy_id,
                    contract_name=spec.contract_name,
                    category=spec.category,
                    original_filename=validated.original_filename,
                    file_ext=validated.file_ext,
                    mime_type=validated.mime_type,
                    file_size=validated.file_size,
                    sha256=validated.sha256,
                    object_key=object_key,
                    status=ArchiveStatus.PENDING_ARCHIVE,
                    registered_by=actor.id,
                    registered_at=now,
                    remark=spec.remark,
                )
                archives.append(archive)
                await status_log_repo.create(
                    archive_id=archive.id,
                    from_status=None,
                    to_status=ArchiveStatus.PENDING_ARCHIVE,
                    action=StatusAction.REGISTER,
                    reason=None,
                    operator_id=actor.id,
                    created_at=now,
                )
                await audit_repo.record(
                    user_id=actor.id,
                    username=actor.username,
                    action=AuditAction.ARCHIVE_UPLOAD,
                    resource_type=AuditResourceType.ARCHIVE,
                    resource_id=str(archive.id),
                    result=AuditResult.SUCCESS,
                    detail={
                        "policy_id": policy_id,
                        "archive_id": archive.id,
                        "original_filename": validated.original_filename,
                        "file_size": validated.file_size,
                        "sha256_prefix": validated.sha256[:12],
                    },
                    ip_address=ip_address,
                    request_id=request_id,
                )
            await session.commit()
        except BaseException:
            # 上传失败（含第 N 个失败）或 DB 写入/提交失败：补偿删除本次已上传对象
            await _compensate_storage(storage, uploaded_keys)
            raise
    finally:
        for validated in validated_files:
            validated.cleanup()

    return archives

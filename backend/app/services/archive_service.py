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
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.domain.entities import (
    ContractArchive,
    Customer,
    InsuranceProduct,
    Policy,
    StatusLog,
)
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResourceType,
    AuditResult,
    FileCategory,
    StatusAction,
)
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.domain.repositories import (
    ArchiveRepository,
    AuditRepository,
    CustomerRepository,
    InsuranceProductRepository,
    PolicyRepository,
    StatusLogRepository,
    UserRepository,
)
from app.domain.status_machine import TRANSITIONS, requires_reason, transition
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


@dataclass(frozen=True, slots=True)
class ArchiveUpdate:
    contract_name: str | None = None
    category: FileCategory | None = None
    remark: str | None = None
    clear_remark: bool = False


@dataclass(frozen=True, slots=True)
class StatusLogView:
    log: StatusLog
    operator_name: str | None


@dataclass(frozen=True, slots=True)
class ArchiveDetail:
    archive: ContractArchive
    policy: Policy
    product: InsuranceProduct
    policyholder: Customer
    insured: Customer
    registered_by_name: str | None
    status_logs: tuple[StatusLogView, ...]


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


async def get_detail(
    *,
    archive_id: int,
    archive_repo: ArchiveRepository,
    policy_repo: PolicyRepository,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    status_log_repo: StatusLogRepository,
    user_repo: UserRepository,
) -> ArchiveDetail:
    archive = await archive_repo.get_by_id(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")
    policy = await policy_repo.get_by_id(archive.policy_id)
    if policy is None:
        raise InfrastructureError("合同档案关联的保单数据缺失")
    product = await product_repo.get_by_id(policy.product_id)
    if product is None:
        raise InfrastructureError("合同档案关联的险种数据缺失")
    policyholder = await customer_repo.get_by_id(policy.policyholder_id)
    insured = await customer_repo.get_by_id(policy.insured_id)
    if policyholder is None or insured is None:
        raise InfrastructureError("合同档案关联的客户数据缺失")

    logs = tuple(await status_log_repo.list_by_archive(archive_id))
    user_ids = {archive.registered_by, *(log.operator_id for log in logs)}
    names: dict[int, str] = {}
    for user_id in user_ids:
        user = await user_repo.get_by_id(user_id)
        if user is not None:
            names[user_id] = user.real_name

    return ArchiveDetail(
        archive=archive,
        policy=policy,
        product=product,
        policyholder=policyholder,
        insured=insured,
        registered_by_name=names.get(archive.registered_by),
        status_logs=tuple(
            StatusLogView(log=log, operator_name=names.get(log.operator_id))
            for log in logs
        ),
    )


async def update_archive(
    session: AsyncSession,
    *,
    archive_id: int,
    actor: Actor,
    update: ArchiveUpdate,
    archive_repo: ArchiveRepository,
    audit_repo: AuditRepository,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ContractArchive:
    archive = await archive_repo.get_by_id(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")
    if archive.status not in {
        ArchiveStatus.PENDING_ARCHIVE,
        ArchiveStatus.PENDING_CORRECTION,
    }:
        raise DomainError(ErrorCode.ARCHIVE_NOT_EDITABLE)

    new_name = archive.contract_name
    if update.contract_name is not None:
        stripped = update.contract_name.strip()
        if not 1 <= len(stripped) <= 200:
            message = "合同名称长度须为 1~200 个字符"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "contract_name", "message": message}],
            )
        new_name = stripped

    new_category = archive.category
    if update.category is not None:
        if not isinstance(update.category, FileCategory):
            message = "文件类别不合法"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "category", "message": message}],
            )
        new_category = update.category

    new_remark = archive.remark
    if update.remark is not None:
        if len(update.remark) > 500:
            message = "备注长度不能超过 500 个字符"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "remark", "message": message}],
            )
        new_remark = update.remark
    elif update.clear_remark:
        new_remark = None

    changed: list[str] = []
    if new_name != archive.contract_name:
        changed.append("contract_name")
    if new_category is not archive.category:
        changed.append("category")
    if new_remark != archive.remark:
        changed.append("remark")

    updated = await archive_repo.update(
        replace(
            archive,
            contract_name=new_name,
            category=new_category,
            remark=new_remark,
        )
    )
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.ARCHIVE_UPDATE,
        resource_type=AuditResourceType.ARCHIVE,
        resource_id=str(archive_id),
        result=AuditResult.SUCCESS,
        detail={"changed": changed},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return updated


async def delete_archive(
    session: AsyncSession,
    *,
    archive_id: int,
    actor: Actor,
    archive_repo: ArchiveRepository,
    status_log_repo: StatusLogRepository,
    audit_repo: AuditRepository,
    storage: Storage,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> bool:
    """删除档案（仅待归档/待补正）：先提交 DB 删除与审计，再清理 MinIO 对象。

    返回对象存储清理是否失败（失败时日志 ERROR，并把该次删除审计的
    detail.storage_cleanup_failed 更新为 True）。
    """
    archive = await archive_repo.get_by_id(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")
    if archive.status not in {
        ArchiveStatus.PENDING_ARCHIVE,
        ArchiveStatus.PENDING_CORRECTION,
    }:
        raise DomainError(ErrorCode.ARCHIVE_NOT_DELETABLE)

    detail: dict[str, object] = {
        "archive_id": archive_id,
        "original_filename": archive.original_filename,
        "storage_cleanup_failed": False,
    }
    await status_log_repo.delete_by_archive(archive_id)
    await archive_repo.delete(archive_id)
    audit = await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.ARCHIVE_DELETE,
        resource_type=AuditResourceType.ARCHIVE,
        resource_id=str(archive_id),
        result=AuditResult.SUCCESS,
        detail=detail,
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()

    object_keys = [
        key
        for key in (archive.object_key, archive.preview_object_key)
        if key is not None
    ]
    failed_keys: list[str] = []
    for object_key in object_keys:
        try:
            await storage.remove_object(object_key)
        except Exception:
            failed_keys.append(object_key)

    if not failed_keys:
        return False

    logger.error(
        "档案删除后对象存储清理失败 archive_id={} failed_count={}",
        archive_id,
        len(failed_keys),
    )
    detail["storage_cleanup_failed"] = True
    try:
        await audit_repo.update_detail(audit.id, detail)
        await session.commit()
    except Exception:
        logger.opt(exception=True).error(
            "更新删除审计清理失败标记失败 archive_id={}", archive_id
        )
    return True


async def change_status(
    session: AsyncSession,
    *,
    archive_id: int,
    action: StatusAction,
    reason: str | None,
    actor: Actor,
    archive_repo: ArchiveRepository,
    status_log_repo: StatusLogRepository,
    audit_repo: AuditRepository,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ContractArchive:
    """状态流转：SELECT ... FOR UPDATE 行锁串行化并发请求，事务内校验并写日志与审计。"""
    archive = await archive_repo.get_for_update(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")

    if action not in TRANSITIONS:
        message = "不支持的状态流转动作"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "action", "message": message}],
        )

    cleaned_reason = reason.strip() if reason is not None else None
    if cleaned_reason == "":
        cleaned_reason = None
    if cleaned_reason is not None and len(cleaned_reason) > 500:
        message = "原因长度不能超过 500 个字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "reason", "message": message}],
        )
    if requires_reason(action) and cleaned_reason is None:
        message = "该操作必须填写原因"
        raise DomainError(
            ErrorCode.REASON_REQUIRED,
            message,
            errors=[{"field": "reason", "message": message}],
        )

    target = transition(archive.status, action)
    now = utcnow()
    new_archived_at = now if target is ArchiveStatus.ARCHIVED else None
    updated = await archive_repo.update(
        replace(archive, status=target, archived_at=new_archived_at)
    )
    await status_log_repo.create(
        archive_id=archive_id,
        from_status=archive.status,
        to_status=target,
        action=action,
        reason=cleaned_reason,
        operator_id=actor.id,
        created_at=now,
    )
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.ARCHIVE_STATUS,
        resource_type=AuditResourceType.ARCHIVE,
        resource_id=str(archive_id),
        result=AuditResult.SUCCESS,
        detail={
            "from": archive.status.value,
            "to": target.value,
            "action": action.value,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return updated

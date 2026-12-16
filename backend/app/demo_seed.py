"""演示数据种子 CLI：把公开数据外壳 + 合成业务数据写入开发库与 MinIO。

运行：
    cd backend && uv run python -m app.demo_seed --archives 12000
    cd backend && uv run python -m app.demo_seed --archives 12000 --seed 20261217
    cd backend && uv run python -m app.demo_seed --archives 12000 --reset

约定：
- 默认追加写入；相同 seed 的确定性保单号已存在时中止（需显式 --reset 清理重建）；
- --reset 仅清理业务表（customers/policies/contract_archives/archive_status_logs/audit_logs）
  与其对应的 MinIO 对象，保留用户/角色/权限/险种；ENVIRONMENT=production 时拒绝重置；
- 演示用户密码取环境变量 DEMO_USER_PASSWORD（校验密码策略），未设置则随机生成且不打印，
  所有演示用户 must_change_password=True；输出只打印数量摘要与耗时，不打印密码/证件号；
- 先将文件写入 MinIO，再在单个事务内批量写库；任一步失败时补偿删除已上传对象。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import secrets
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import anyio
from loguru import logger
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import FernetCipher, IdNumberHasher, hash_password
from app.domain.demo_generator import (
    DEMO_ARCHIVES_DEFAULT,
    DEMO_PRODUCTS,
    DEMO_SEED_DEFAULT,
    DEMO_USERS,
    DemoArchive,
    DemoAuditEntry,
    DemoDataset,
    DemoSourceData,
    generate_demo_dataset,
)
from app.domain.enums import ArchiveStatus, AuditAction, ProductStatus, RoleCode
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.domain.identity import validate_password_policy
from app.domain.storage import Storage
from app.infrastructure.db.models import (
    ArchiveStatusLog as ArchiveStatusLogModel,
)
from app.infrastructure.db.models import (
    AuditLog as AuditLogModel,
)
from app.infrastructure.db.models import (
    ContractArchive as ContractArchiveModel,
)
from app.infrastructure.db.models import (
    Customer as CustomerModel,
)
from app.infrastructure.db.models import (
    InsuranceProduct as ProductModel,
)
from app.infrastructure.db.models import (
    Policy as PolicyModel,
)
from app.infrastructure.db.models import (
    Role as RoleModel,
)
from app.infrastructure.db.models import (
    User as UserModel,
)
from app.infrastructure.db.models import (
    UserRole as UserRoleModel,
)
from app.infrastructure.demo.files import FileRenderContext, generate_file_bytes

_DATA_DIR = Path(__file__).resolve().parent / "demo_data"
_MAX_ARCHIVES = 50_000
_INSERT_CHUNK_SIZE = 1000
_UPLOAD_BATCH_SIZE = 64
_UPLOAD_CONCURRENCY = 8

_STATUS_LABELS: dict[str, str] = {
    ArchiveStatus.PENDING_ARCHIVE.value: "待归档",
    ArchiveStatus.PENDING_CORRECTION.value: "待补正",
    ArchiveStatus.ARCHIVED.value: "已归档",
    ArchiveStatus.VOIDED.value: "已作废",
}
_REQUIRED_ROLE_CODES: tuple[str, ...] = (
    RoleCode.ADMIN.value,
    RoleCode.BUSINESS.value,
    RoleCode.CLAIMS.value,
    RoleCode.SERVICE.value,
)


@dataclass(frozen=True, slots=True)
class DemoSeedOptions:
    archives: int = DEMO_ARCHIVES_DEFAULT
    seed: int = DEMO_SEED_DEFAULT
    reset: bool = False


@dataclass(frozen=True, slots=True)
class DemoSeedReport:
    users_created: int
    users_reused: int
    products_created: int
    products_existing: int
    customers_created: int
    policies_created: int
    archives_created: int
    archive_status_counts: dict[str, int]
    status_logs_created: int
    audits_created: int
    objects_uploaded: int
    reset_performed: bool
    reset_rows_deleted: dict[str, int]
    reset_objects_removed: int
    elapsed_seconds: float


@dataclass(frozen=True, slots=True)
class UploadedFile:
    object_key: str
    file_size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class _SetupResult:
    users_by_username: dict[str, int]
    products_by_code: dict[str, int]
    users_created: int
    users_reused: int
    products_created: int
    products_existing: int


def _load_sources() -> DemoSourceData:
    def read_lines(name: str) -> tuple[str, ...]:
        text = (_DATA_DIR / name).read_text(encoding="utf-8")
        return tuple(line.strip() for line in text.splitlines() if line.strip())

    return DemoSourceData(
        person_names=read_lines("person_names.txt"),
        company_names=read_lines("company_names.txt"),
        area_codes=read_lines("area_codes.txt"),
    )


def _random_demo_password() -> str:
    """生成满足密码策略（≥8 位且含字母与数字）的一次性随机密码，不落盘不打印。"""
    return f"Demo{secrets.token_hex(8)}9A"


async def _next_table_id(session: AsyncSession, model: Any) -> int:
    current = await session.scalar(select(func.coalesce(func.max(model.id), 0)))
    return int(current or 0) + 1


async def _bulk_insert(
    session: AsyncSession,
    model: Any,
    rows: Sequence[dict[str, Any]],
    *,
    chunk_size: int = _INSERT_CHUNK_SIZE,
) -> None:
    for start in range(0, len(rows), chunk_size):
        chunk = list(rows[start : start + chunk_size])
        if chunk:
            await session.execute(insert(model), chunk)


async def _ensure_no_duplicate(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """已有演示用户登记过保单/档案时视为演示数据已存在（与运行时间、archives 参数无关）。"""
    demo_usernames = [spec.username for spec in DEMO_USERS]
    async with session_factory() as session:
        user_ids = list(
            (
                await session.scalars(
                    select(UserModel.id).where(UserModel.username.in_(demo_usernames))
                )
            ).all()
        )
        existing: int | None = None
        if user_ids:
            existing = (
                await session.scalars(
                    select(PolicyModel.id).where(PolicyModel.created_by.in_(user_ids)).limit(1)
                )
            ).first()
            if existing is None:
                existing = (
                    await session.scalars(
                        select(ContractArchiveModel.id)
                        .where(ContractArchiveModel.registered_by.in_(user_ids))
                        .limit(1)
                    )
                ).first()
    if existing is not None:
        raise DomainError(
            ErrorCode.DUPLICATE_RESOURCE,
            "检测到已有演示数据；如需重建请使用 --reset",
        )


async def _validate_prerequisites(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    """在任何破坏性操作前校验演示密码策略、预置角色与管理员账号。"""
    env_password = os.environ.get("DEMO_USER_PASSWORD") or None
    if env_password is not None:
        validate_password_policy(env_password)
    async with session_factory() as session:
        role_codes = set(
            (
                await session.scalars(
                    select(RoleModel.code).where(RoleModel.code.in_(_REQUIRED_ROLE_CODES))
                )
            ).all()
        )
        if any(code not in role_codes for code in _REQUIRED_ROLE_CODES):
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                "缺少预置角色，请先执行 python -m app.seed",
            )
        admin_id = (
            await session.scalars(
                select(UserModel.id).where(UserModel.username == settings.admin_username)
            )
        ).first()
        if admin_id is None:
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                f"缺少管理员账号 {settings.admin_username}，请先执行 python -m app.seed",
            )


async def _reset_business_data(
    session_factory: async_sessionmaker[AsyncSession],
    storage: Storage,
) -> tuple[dict[str, int], int]:
    """清理业务表与本库档案对应的 MinIO 对象；保留用户/角色/权限/险种。"""
    async with session_factory() as session:
        try:
            key_rows = (
                await session.execute(
                    select(
                        ContractArchiveModel.object_key,
                        ContractArchiveModel.preview_object_key,
                        ContractArchiveModel.sha256,
                        ContractArchiveModel.file_ext,
                    )
                )
            ).all()
            object_keys: set[str] = set()
            for object_key, preview_key, sha256, file_ext in key_rows:
                if isinstance(object_key, str) and object_key:
                    object_keys.add(object_key)
                if isinstance(preview_key, str) and preview_key:
                    object_keys.add(preview_key)
                if file_ext == "ofd":
                    object_keys.add(f"previews/{sha256}.pdf")
            models: tuple[tuple[str, Any], ...] = (
                ("archive_status_logs", ArchiveStatusLogModel),
                ("audit_logs", AuditLogModel),
                ("contract_archives", ContractArchiveModel),
                ("policies", PolicyModel),
                ("customers", CustomerModel),
            )
            counts: dict[str, int] = {}
            for table_name, model in models:
                counts[table_name] = int(
                    await session.scalar(select(func.count()).select_from(model)) or 0
                )
            summary = "、".join(f"{table} {count}" for table, count in counts.items())
            print(f"[demo] 即将清理业务数据: {summary}", flush=True)
            for _, model in models:
                await session.execute(delete(model))
            await session.commit()
        except BaseException:
            await session.rollback()
            raise

    removed = 0
    for object_key in sorted(object_keys):
        try:
            await storage.remove_object(object_key)
            removed += 1
        except Exception as exc:
            logger.warning(
                "清理演示对象失败 object_key={} error={}", object_key, type(exc).__name__
            )
    return counts, removed


async def _ensure_setup(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    demo_user_created_at: datetime,
) -> _SetupResult:
    """校验并补齐预置角色、管理员、演示用户与 10 个演示险种（幂等）。"""
    env_password = os.environ.get("DEMO_USER_PASSWORD") or None

    async with session_factory() as session:
        try:
            role_rows = (
                await session.scalars(
                    select(RoleModel).where(RoleModel.code.in_(_REQUIRED_ROLE_CODES))
                )
            ).all()
            role_ids = {row.code: row.id for row in role_rows}
            missing_roles = [code for code in _REQUIRED_ROLE_CODES if code not in role_ids]
            if missing_roles:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    "缺少预置角色，请先执行 python -m app.seed",
                )
            admin = (
                await session.scalars(
                    select(UserModel).where(UserModel.username == settings.admin_username)
                )
            ).first()
            if admin is None:
                raise DomainError(
                    ErrorCode.VALIDATION_ERROR,
                    f"缺少管理员账号 {settings.admin_username}，请先执行 python -m app.seed",
                )

            user_ids: dict[str, int] = {admin.username: admin.id}
            demo_usernames = [spec.username for spec in DEMO_USERS]
            existing_users = {
                row.username: row
                for row in (
                    await session.scalars(
                        select(UserModel).where(UserModel.username.in_(demo_usernames))
                    )
                ).all()
            }
            users_created = 0
            users_reused = 0
            for spec in DEMO_USERS:
                existing = existing_users.get(spec.username)
                if existing is not None:
                    user_ids[spec.username] = existing.id
                    users_reused += 1
                    continue
                password = env_password or _random_demo_password()
                password_hash = await hash_password(password)
                user = UserModel(
                    username=spec.username,
                    password_hash=password_hash,
                    real_name=spec.real_name,
                    phone=spec.phone,
                    status=spec.status.value,
                    must_change_password=True,
                    created_at=demo_user_created_at,
                    updated_at=demo_user_created_at,
                )
                session.add(user)
                await session.flush()
                for role_code in spec.role_codes:
                    session.add(
                        UserRoleModel(user_id=user.id, role_id=role_ids[role_code.value])
                    )
                user_ids[spec.username] = user.id
                users_created += 1

            demo_product_codes = [product.code for product in DEMO_PRODUCTS]
            existing_products = {
                row.code: row
                for row in (
                    await session.scalars(
                        select(ProductModel).where(ProductModel.code.in_(demo_product_codes))
                    )
                ).all()
            }
            product_ids: dict[str, int] = {}
            products_created = 0
            products_existing = 0
            for product in DEMO_PRODUCTS:
                existing_product = existing_products.get(product.code)
                if existing_product is not None:
                    product_ids[product.code] = existing_product.id
                    products_existing += 1
                    continue
                new_product = ProductModel(
                    code=product.code,
                    name=product.name,
                    status=ProductStatus.ACTIVE.value,
                )
                session.add(new_product)
                await session.flush()
                product_ids[product.code] = new_product.id
                products_created += 1

            await session.commit()
        except BaseException:
            await session.rollback()
            raise

    return _SetupResult(
        users_by_username=user_ids,
        products_by_code=product_ids,
        users_created=users_created,
        users_reused=users_reused,
        products_created=products_created,
        products_existing=products_existing,
    )


async def _remove_keys_best_effort(storage: Storage, object_keys: Sequence[str]) -> None:
    for object_key in reversed(list(object_keys)):
        try:
            await storage.remove_object(object_key)
        except Exception as exc:
            logger.error(
                "补偿删除演示对象失败 object_key={} error={}", object_key, type(exc).__name__
            )


async def _compensate_storage(
    storage: Storage,
    uploaded: Mapping[str, UploadedFile],
) -> None:
    await _remove_keys_best_effort(storage, [info.object_key for info in uploaded.values()])


async def _upload_archive_files(
    storage: Storage,
    dataset: DemoDataset,
    tmp_dir: Path,
    *,
    concurrency: int = _UPLOAD_CONCURRENCY,
    batch_size: int = _UPLOAD_BATCH_SIZE,
) -> dict[str, UploadedFile]:
    """生成真实文件字节并在临时目录落盘后并发上传 MinIO；失败时清理已尝试对象与临时文件。"""
    uploaded: dict[str, UploadedFile] = {}
    attempted_keys: list[str] = []
    archives = dataset.archives
    policy_by_ref = {policy.ref: policy for policy in dataset.policies}
    semaphore = anyio.Semaphore(concurrency)

    try:
        for batch_start in range(0, len(archives), batch_size):
            batch = archives[batch_start : batch_start + batch_size]
            pending: list[tuple[DemoArchive, Path, str, UploadedFile]] = []
            temp_paths: list[Path] = []
            first_error: Exception | None = None
            try:
                for offset, archive in enumerate(batch):
                    context = FileRenderContext(
                        archive_ref=archive.ref,
                        policy_number=policy_by_ref[archive.policy_ref].policy_number,
                        contract_name=archive.contract_name,
                        category=archive.category.value,
                        registered_at=archive.registered_at,
                    )
                    data = generate_file_bytes(archive.file_ext, context)
                    object_key = (
                        f"contracts/{archive.registered_at:%Y}/{archive.registered_at:%m}/"
                        f"{uuid4()}"
                    )
                    path = tmp_dir / f"{batch_start + offset}.{archive.file_ext}"
                    path.write_bytes(data)
                    temp_paths.append(path)
                    attempted_keys.append(object_key)
                    pending.append(
                        (
                            archive,
                            path,
                            object_key,
                            UploadedFile(
                                object_key=object_key,
                                file_size=len(data),
                                sha256=hashlib.sha256(data).hexdigest(),
                            ),
                        )
                    )

                async def _worker(
                    archive: DemoArchive,
                    path: Path,
                    object_key: str,
                    info: UploadedFile,
                ) -> None:
                    nonlocal first_error
                    async with semaphore:
                        # 失败后不再启动新上传，但等待在途上传完成，随后统一按 attempted_keys 补偿
                        if first_error is not None:
                            return
                        try:
                            await storage.upload_file(object_key, path, archive.mime_type)
                            uploaded[archive.ref] = info
                        except Exception as exc:
                            if first_error is None:
                                first_error = exc

                async with anyio.create_task_group() as upload_scope:
                    for archive, path, object_key, info in pending:
                        upload_scope.start_soon(_worker, archive, path, object_key, info)
            finally:
                for path in temp_paths:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logger.warning("清理临时演示文件失败 path={}", path.name)

            if first_error is not None:
                raise first_error
    except BaseException:
        # 可能已有在途上传成功但未记录到 uploaded，按本批及之前所有尝试过的对象键尽力删除
        await _remove_keys_best_effort(storage, attempted_keys)
        raise

    return uploaded


def _require_ref(entry: DemoAuditEntry) -> str:
    if entry.resource_ref is None:
        raise ValueError(f"审计记录缺少资源引用：{entry.action.value}")
    return entry.resource_ref


def _build_audit_row(
    *,
    audit_id: int,
    entry: DemoAuditEntry,
    user_id_by_name: Mapping[str, int],
    product_id_by_code: Mapping[str, int],
    policy_id_by_ref: Mapping[str, int],
    archive_id_by_ref: Mapping[str, int],
    archive_by_ref: Mapping[str, DemoArchive],
    uploaded: Mapping[str, UploadedFile],
) -> dict[str, Any]:
    username = entry.username
    user_id = user_id_by_name.get(username) if username is not None else None
    resource_id: str | None = None
    detail: dict[str, Any] | None = (
        dict(entry.detail) if entry.detail is not None else None
    )

    if entry.action is AuditAction.POLICY_REGISTER:
        policy_ref = _require_ref(entry)
        resource_id = str(policy_id_by_ref[policy_ref])
        raw_detail = entry.detail or {}
        detail = {
            "policy_number": raw_detail["policy_number"],
            "product_id": product_id_by_code[str(raw_detail["product_code"])],
        }
    elif entry.action is AuditAction.ARCHIVE_UPLOAD:
        archive_ref = _require_ref(entry)
        archive = archive_by_ref[archive_ref]
        archive_id = archive_id_by_ref[archive_ref]
        info = uploaded[archive_ref]
        resource_id = str(archive_id)
        detail = {
            "policy_id": policy_id_by_ref[archive.policy_ref],
            "archive_id": archive_id,
            "original_filename": archive.original_filename,
            "file_size": info.file_size,
            "sha256_prefix": info.sha256[:12],
        }
    elif entry.action is AuditAction.ARCHIVE_STATUS:
        resource_id = str(archive_id_by_ref[_require_ref(entry)])
    elif entry.action is AuditAction.ARCHIVE_UPDATE:
        resource_id = str(archive_id_by_ref[_require_ref(entry)])
        detail = dict(entry.detail) if entry.detail is not None else None
    elif entry.action is AuditAction.FILE_PREVIEW:
        archive_id = archive_id_by_ref[_require_ref(entry)]
        raw_detail = entry.detail or {}
        resource_id = str(archive_id)
        detail = {
            "archive_id": archive_id,
            "format": raw_detail["format"],
            "converted": bool(raw_detail["converted"]),
        }
    elif entry.action is AuditAction.FILE_DOWNLOAD:
        archive_id = archive_id_by_ref[_require_ref(entry)]
        raw_detail = entry.detail or {}
        resource_id = str(archive_id)
        detail = {"archive_id": archive_id, "format": raw_detail["format"]}
    elif entry.action is AuditAction.LOGIN_SUCCESS:
        target_username = _require_ref(entry)
        resource_id = str(user_id_by_name[target_username])
        detail = None
    elif entry.action is AuditAction.LOGIN_FAILURE:
        resource_id = str(user_id) if user_id is not None else None
        detail = dict(entry.detail) if entry.detail is not None else None
    elif entry.action is AuditAction.STATS_EXPORT:
        resource_id = None
        detail = dict(entry.detail) if entry.detail is not None else None

    return {
        "id": audit_id,
        "user_id": user_id,
        "username": username,
        "action": entry.action.value,
        "resource_type": entry.resource_type.value,
        "resource_id": resource_id,
        "result": entry.result.value,
        "detail": detail,
        "ip_address": entry.ip_address,
        "request_id": entry.request_id,
        "created_at": entry.created_at,
    }


async def _write_dataset(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    dataset: DemoDataset,
    uploaded: Mapping[str, UploadedFile],
    setup: _SetupResult,
) -> tuple[int, int]:
    cipher = FernetCipher(settings.fernet_key)
    hasher = IdNumberHasher(settings.id_hash_secret)

    async with session_factory() as session:
        try:
            customer_base = await _next_table_id(session, CustomerModel)
            policy_base = await _next_table_id(session, PolicyModel)
            archive_base = await _next_table_id(session, ContractArchiveModel)
            log_base = await _next_table_id(session, ArchiveStatusLogModel)
            audit_base = await _next_table_id(session, AuditLogModel)

            customer_id_by_ref: dict[str, int] = {}
            customer_rows: list[dict[str, Any]] = []
            for offset, customer in enumerate(dataset.customers):
                customer_id = customer_base + offset
                customer_id_by_ref[customer.ref] = customer_id
                customer_rows.append(
                    {
                        "id": customer_id,
                        "name": customer.name,
                        "id_type": customer.id_type.value,
                        "id_number_encrypted": cipher.encrypt(customer.id_number),
                        "id_number_hash": hasher.hash(customer.id_number),
                        "id_number_masked": customer.id_number_masked,
                        "phone": customer.phone,
                        "created_by": setup.users_by_username[customer.created_by_username],
                        "created_at": customer.created_at,
                        "updated_at": customer.created_at,
                    }
                )

            policy_id_by_ref: dict[str, int] = {}
            policy_rows: list[dict[str, Any]] = []
            for offset, policy in enumerate(dataset.policies):
                policy_id = policy_base + offset
                policy_id_by_ref[policy.ref] = policy_id
                policy_rows.append(
                    {
                        "id": policy_id,
                        "policy_number": policy.policy_number,
                        "product_id": setup.products_by_code[policy.product_code],
                        "policyholder_id": customer_id_by_ref[policy.policyholder_ref],
                        "insured_id": customer_id_by_ref[policy.insured_ref],
                        "effective_date": policy.effective_date,
                        "expiry_date": policy.expiry_date,
                        "remark": policy.remark,
                        "created_by": setup.users_by_username[policy.created_by_username],
                        "created_at": policy.created_at,
                        "updated_at": policy.created_at,
                    }
                )

            archive_id_by_ref: dict[str, int] = {}
            archive_rows: list[dict[str, Any]] = []
            for offset, archive in enumerate(dataset.archives):
                archive_id = archive_base + offset
                archive_id_by_ref[archive.ref] = archive_id
                info = uploaded[archive.ref]
                archive_rows.append(
                    {
                        "id": archive_id,
                        "policy_id": policy_id_by_ref[archive.policy_ref],
                        "contract_name": archive.contract_name,
                        "category": archive.category.value,
                        "original_filename": archive.original_filename,
                        "file_ext": archive.file_ext,
                        "mime_type": archive.mime_type,
                        "file_size": info.file_size,
                        "sha256": info.sha256,
                        "object_key": info.object_key,
                        "preview_object_key": None,
                        "status": archive.status.value,
                        "registered_by": setup.users_by_username[
                            archive.registered_by_username
                        ],
                        "registered_at": archive.registered_at,
                        "archived_at": archive.archived_at,
                        "remark": archive.remark,
                        "created_at": archive.registered_at,
                        "updated_at": archive.updated_at,
                    }
                )

            log_rows: list[dict[str, Any]] = []
            next_log_id = log_base
            for archive in dataset.archives:
                archive_id = archive_id_by_ref[archive.ref]
                for status_log in archive.status_logs:
                    log_rows.append(
                        {
                            "id": next_log_id,
                            "archive_id": archive_id,
                            "from_status": (
                                status_log.from_status.value
                                if status_log.from_status is not None
                                else None
                            ),
                            "to_status": status_log.to_status.value,
                            "action": status_log.action.value,
                            "reason": status_log.reason,
                            "operator_id": setup.users_by_username[
                                status_log.operator_username
                            ],
                            "created_at": status_log.created_at,
                        }
                    )
                    next_log_id += 1

            archive_by_ref = {archive.ref: archive for archive in dataset.archives}
            audit_rows = [
                _build_audit_row(
                    audit_id=audit_base + offset,
                    entry=entry,
                    user_id_by_name=setup.users_by_username,
                    product_id_by_code=setup.products_by_code,
                    policy_id_by_ref=policy_id_by_ref,
                    archive_id_by_ref=archive_id_by_ref,
                    archive_by_ref=archive_by_ref,
                    uploaded=uploaded,
                )
                for offset, entry in enumerate(dataset.audits)
            ]

            await _bulk_insert(session, CustomerModel, customer_rows)
            await _bulk_insert(session, PolicyModel, policy_rows)
            await _bulk_insert(session, ContractArchiveModel, archive_rows)
            await _bulk_insert(session, ArchiveStatusLogModel, log_rows)
            await _bulk_insert(session, AuditLogModel, audit_rows)
            await session.commit()
        except BaseException:
            await session.rollback()
            raise

    return len(log_rows), len(audit_rows)


async def demo_seed(
    session_factory: async_sessionmaker[AsyncSession],
    storage: Storage,
    settings: Settings,
    *,
    options: DemoSeedOptions | None = None,
    now: datetime | None = None,
    sources: DemoSourceData | None = None,
) -> DemoSeedReport:
    """生成并写入演示数据；返回数量摘要（函数本身不打印摘要，CLI 负责输出）。"""
    opts = options or DemoSeedOptions()
    if not 1 <= opts.archives <= _MAX_ARCHIVES:
        raise ValueError(f"--archives 需在 1~{_MAX_ARCHIVES} 之间")
    if opts.reset and settings.environment.strip().lower() == "production":
        raise DomainError(
            ErrorCode.FORBIDDEN,
            "生产环境禁止执行演示数据重置（--reset）",
        )

    started = time.monotonic()
    source_data = sources or _load_sources()
    now_dt = now if now is not None else datetime.now(UTC).replace(microsecond=0)
    dataset = generate_demo_dataset(
        opts.archives,
        seed=opts.seed,
        now=now_dt,
        sources=source_data,
        admin_username=settings.admin_username,
    )

    await _validate_prerequisites(session_factory, settings)

    reset_rows: dict[str, int] = {}
    reset_objects_removed = 0
    if opts.reset:
        reset_rows, reset_objects_removed = await _reset_business_data(
            session_factory, storage
        )
    else:
        await _ensure_no_duplicate(session_factory)

    earliest_activity = min(policy.created_at for policy in dataset.policies)
    demo_user_created_at = (earliest_activity - timedelta(days=30)).replace(microsecond=0)
    setup = await _ensure_setup(
        session_factory,
        settings,
        demo_user_created_at=demo_user_created_at,
    )

    with tempfile.TemporaryDirectory(prefix="ica-demo-") as tmp_name:
        uploaded = await _upload_archive_files(storage, dataset, Path(tmp_name))

    try:
        log_count, audit_count = await _write_dataset(
            session_factory, settings, dataset, uploaded, setup
        )
    except BaseException:
        await _compensate_storage(storage, uploaded)
        raise

    status_counts = Counter(archive.status.value for archive in dataset.archives)
    elapsed = time.monotonic() - started
    return DemoSeedReport(
        users_created=setup.users_created,
        users_reused=setup.users_reused,
        products_created=setup.products_created,
        products_existing=setup.products_existing,
        customers_created=len(dataset.customers),
        policies_created=len(dataset.policies),
        archives_created=len(dataset.archives),
        archive_status_counts={
            status.value: status_counts.get(status.value, 0) for status in ArchiveStatus
        },
        status_logs_created=log_count,
        audits_created=audit_count,
        objects_uploaded=len(uploaded),
        reset_performed=opts.reset,
        reset_rows_deleted=reset_rows,
        reset_objects_removed=reset_objects_removed,
        elapsed_seconds=elapsed,
    )


def format_report(report: DemoSeedReport) -> str:
    status_text = " / ".join(
        f"{_STATUS_LABELS.get(status, status)} {report.archive_status_counts.get(status, 0)}"
        for status in (status.value for status in ArchiveStatus)
    )
    lines = [
        f"[demo] 演示数据生成完成（耗时 {report.elapsed_seconds:.1f}s）",
        (
            f"[demo] 用户: 新增 {report.users_created}，复用 {report.users_reused}"
            "（密码不打印；可用 DEMO_USER_PASSWORD 指定或管理员重置）"
        ),
        (
            f"[demo] 险种: 新增 {report.products_created}，"
            f"已存在 {report.products_existing}"
        ),
        (
            f"[demo] 客户: {report.customers_created} / 保单: {report.policies_created} / "
            f"档案: {report.archives_created}"
        ),
        f"[demo] 档案状态: {status_text}",
        (
            f"[demo] 状态日志: {report.status_logs_created} / "
            f"审计日志: {report.audits_created} / MinIO 对象: {report.objects_uploaded}"
        ),
    ]
    if report.reset_performed:
        deleted_text = "、".join(
            f"{table} {count}" for table, count in report.reset_rows_deleted.items()
        )
        lines.append(
            f"[demo] 已重置业务数据: {deleted_text}；"
            f"已删除 MinIO 对象 {report.reset_objects_removed}"
        )
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.demo_seed",
        description="生成真实感演示数据（客户/保单/合同档案/状态日志/审计日志及 MinIO 文件）",
    )
    parser.add_argument(
        "--archives",
        type=int,
        default=DEMO_ARCHIVES_DEFAULT,
        help=f"生成的合同档案数量（1~{_MAX_ARCHIVES}，默认 {DEMO_ARCHIVES_DEFAULT}）",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=DEMO_SEED_DEFAULT,
        help=f"随机种子（相同种子生成结果一致，默认 {DEMO_SEED_DEFAULT}）",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="先清理业务表及 MinIO 业务对象再生成（保留用户/角色/权限/险种，生产环境禁用）",
    )
    args = parser.parse_args(argv)
    if not 1 <= args.archives <= _MAX_ARCHIVES:
        parser.error(f"--archives 需在 1~{_MAX_ARCHIVES} 之间")
    return args


async def _main(argv: Sequence[str] | None = None) -> int:
    from app.infrastructure.db.session import dispose_engine, get_sessionmaker
    from app.infrastructure.storage.minio_storage import MinioStorage

    args = _parse_args(argv)
    settings = get_settings()
    storage = MinioStorage(
        endpoint=settings.minio_endpoint,
        access_key=settings.minio_root_user,
        secret_key=settings.minio_root_password,
        bucket=settings.minio_bucket,
        secure=settings.minio_secure,
    )
    try:
        await storage.ensure_bucket()
        report = await demo_seed(
            get_sessionmaker(),
            storage,
            settings,
            options=DemoSeedOptions(
                archives=args.archives, seed=args.seed, reset=args.reset
            ),
        )
    except DomainError as exc:
        print(f"[demo] 已中止：{exc.message}", file=sys.stderr)
        return 1
    except InfrastructureError as exc:
        print(f"[demo] 执行失败：{exc.message}", file=sys.stderr)
        return 1
    except Exception as exc:
        logger.opt(exception=exc).error("演示数据生成失败")
        print("[demo] 执行失败，请检查数据库/MinIO 连接与日志", file=sys.stderr)
        return 1
    finally:
        await dispose_engine()
    print(format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))

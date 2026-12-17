"""领域实体（不可变 dataclass）与分页对象；状态/类别字段使用领域枚举表达约束。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResourceType,
    AuditResult,
    FileCategory,
    IdType,
    ProductStatus,
    StatusAction,
    UserStatus,
)


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: tuple[T, ...]
    total: int
    page: int
    page_size: int


@dataclass(frozen=True, slots=True)
class User:
    id: int
    username: str
    password_hash: str
    real_name: str
    phone: str | None
    status: UserStatus
    must_change_password: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Role:
    id: int
    code: str
    name: str
    description: str | None
    is_builtin: bool
    permission_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Permission:
    id: int
    code: str
    name: str
    module: str
    type: str
    sort_order: int


@dataclass(frozen=True, slots=True)
class Customer:
    id: int
    name: str
    id_type: IdType
    id_number_encrypted: str
    id_number_hash: str
    id_number_masked: str
    phone: str | None
    created_by: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InsuranceProduct:
    id: int
    code: str
    name: str
    status: ProductStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Policy:
    id: int
    policy_number: str
    product_id: int
    policyholder_id: int
    insured_id: int
    effective_date: date
    expiry_date: date
    remark: str | None
    created_by: int
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class PolicyListRow:
    """保单台账列表行：保单实体 + 险种/客户/登记人展示字段与档案数量汇总。"""

    policy: Policy
    product_name: str
    policyholder_name: str
    insured_name: str
    archive_count: int
    archived_count: int
    created_by_name: str | None


@dataclass(frozen=True, slots=True)
class ContractArchive:
    id: int
    policy_id: int
    contract_name: str
    category: FileCategory
    original_filename: str
    file_ext: str
    mime_type: str
    file_size: int
    sha256: str
    object_key: str
    preview_object_key: str | None
    status: ArchiveStatus
    registered_by: int
    registered_at: datetime
    archived_at: datetime | None
    remark: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StatusLog:
    id: int
    archive_id: int
    from_status: ArchiveStatus | None
    to_status: ArchiveStatus
    action: StatusAction
    reason: str | None
    operator_id: int
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ArchiveSearchRow:
    """归档检索结果行：档案实体 + 关联保单/险种/客户/登记人的展示字段。"""

    archive: ContractArchive
    policy_number: str
    product_name: str
    policyholder_name: str
    insured_name: str
    registered_by_name: str | None


@dataclass(frozen=True, slots=True)
class ArchiveExportRow:
    """明细导出结果行：包含脱敏证件号与备注等导出列所需字段。"""

    archive: ContractArchive
    policy_number: str
    product_name: str
    policyholder_name: str
    policyholder_id_number_masked: str
    insured_name: str
    insured_id_number_masked: str
    registered_by_name: str | None


@dataclass(frozen=True, slots=True)
class AuditLog:
    id: int
    user_id: int | None
    username: str | None
    action: AuditAction
    resource_type: AuditResourceType
    resource_id: str | None
    result: AuditResult
    detail: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None
    created_at: datetime

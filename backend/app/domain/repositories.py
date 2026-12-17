"""仓储接口（领域层 Protocol）：基础设施层用 SQLAlchemy 实现，测试用内存 Fake 实现。

约定：
- 所有方法均为 async；实现类持有会话/存储，不在方法签名中暴露框架类型；
- 仓储不自行 commit（事务边界在应用层服务中）；需要生成 id 时由实现 flush；
- 查询不到的单个实体返回 None；更新不存在的实体抛 DomainError(NOT_FOUND)；
- 实体为不可变 dataclass，修改通过构造新实体后调用 update(entity) 完成。
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Protocol

from app.domain.entities import (
    ArchiveExportRow,
    ArchiveSearchRow,
    AuditLog,
    ContractArchive,
    Customer,
    InsuranceProduct,
    Page,
    Permission,
    Policy,
    PolicyListRow,
    Role,
    StatusLog,
    User,
)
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
from app.domain.filters import ArchiveFilter


class UserRepository(Protocol):
    async def get_by_id(self, user_id: int) -> User | None: ...

    async def get_by_username(self, username: str) -> User | None: ...

    async def get_by_username_exists(self, username: str) -> bool: ...

    async def list_paged(
        self,
        *,
        page: int,
        page_size: int,
        status: UserStatus | None = None,
        keyword: str | None = None,
    ) -> Page[User]: ...

    async def create(
        self,
        *,
        username: str,
        password_hash: str,
        real_name: str,
        phone: str | None,
        status: UserStatus = UserStatus.PENDING,
        must_change_password: bool = False,
    ) -> User: ...

    async def update(self, user: User) -> User: ...

    async def set_roles(self, user_id: int, role_ids: Sequence[int]) -> None: ...

    async def count_active_admins(self) -> int: ...


class RoleRepository(Protocol):
    async def get_by_id(self, role_id: int) -> Role | None: ...

    async def get_by_code(self, code: str) -> Role | None: ...

    async def get_by_ids(self, role_ids: Sequence[int]) -> list[Role]: ...

    async def list_roles_with_permissions(self) -> list[Role]: ...

    async def get_roles_for_user(self, user_id: int) -> list[Role]: ...

    async def replace_role_permissions(
        self, role_id: int, permission_ids: Sequence[int]
    ) -> None: ...


class PermissionRepository(Protocol):
    async def list_all(self) -> list[Permission]: ...

    async def list_by_ids(self, permission_ids: Sequence[int]) -> list[Permission]: ...

    async def get_permission_codes_for_user(self, user_id: int) -> frozenset[str]: ...


class CustomerRepository(Protocol):
    async def get_by_id(self, customer_id: int) -> Customer | None: ...

    async def find_by_identity(self, id_type: IdType, id_number_hash: str) -> Customer | None: ...

    async def create(
        self,
        *,
        name: str,
        id_type: IdType,
        id_number_encrypted: str,
        id_number_hash: str,
        id_number_masked: str,
        phone: str | None,
        created_by: int,
    ) -> Customer: ...

    async def search(
        self,
        *,
        keyword: str | None = None,
        id_type: IdType | None = None,
        id_number_hash: str | None = None,
        limit: int = 20,
    ) -> list[Customer]: ...


class InsuranceProductRepository(Protocol):
    async def list(self, *, include_disabled: bool = False) -> list[InsuranceProduct]: ...

    async def get_by_id(self, product_id: int) -> InsuranceProduct | None: ...

    async def get_by_code(self, code: str) -> InsuranceProduct | None: ...

    async def get_by_name(self, name: str) -> InsuranceProduct | None: ...

    async def create(
        self, *, code: str, name: str, status: ProductStatus = ProductStatus.ACTIVE
    ) -> InsuranceProduct: ...

    async def update(self, product: InsuranceProduct) -> InsuranceProduct: ...


class PolicyRepository(Protocol):
    async def get_by_id(self, policy_id: int) -> Policy | None: ...

    async def get_by_number(self, policy_number: str) -> Policy | None: ...

    async def create(
        self,
        *,
        policy_number: str,
        product_id: int,
        policyholder_id: int,
        insured_id: int,
        effective_date: date,
        expiry_date: date,
        remark: str | None,
        created_by: int,
    ) -> Policy: ...

    async def update(self, policy: Policy) -> Policy: ...


class PolicyQueryRepository(Protocol):
    """保单台账分页查询端口（只读查询）。"""

    async def list_paged(
        self,
        *,
        policy_number: str | None,
        product_id: int | None,
        created_by: int | None,
        page: int,
        page_size: int,
    ) -> Page[PolicyListRow]: ...


class ArchiveRepository(Protocol):
    async def get_by_id(self, archive_id: int) -> ContractArchive | None: ...

    async def get_for_update(self, archive_id: int) -> ContractArchive | None: ...

    async def list_by_policy(self, policy_id: int) -> list[ContractArchive]: ...

    async def create(
        self,
        *,
        policy_id: int,
        contract_name: str,
        category: FileCategory,
        original_filename: str,
        file_ext: str,
        mime_type: str,
        file_size: int,
        sha256: str,
        object_key: str,
        status: ArchiveStatus = ArchiveStatus.PENDING_ARCHIVE,
        registered_by: int,
        registered_at: datetime,
        remark: str | None,
    ) -> ContractArchive: ...

    async def update(self, archive: ContractArchive) -> ContractArchive: ...

    async def delete(self, archive_id: int) -> None: ...

    async def exists_archived_for_policy(self, policy_id: int) -> bool: ...

    async def search(
        self,
        *,
        archive_filter: ArchiveFilter,
        id_number_hashes: Sequence[str],
        page: int,
        page_size: int,
    ) -> Page[ArchiveSearchRow]: ...

    async def count(
        self,
        *,
        archive_filter: ArchiveFilter,
        id_number_hashes: Sequence[str],
    ) -> int: ...

    async def list_registrars(self) -> list[tuple[int, str]]: ...

    async def list_for_export(
        self,
        *,
        archive_filter: ArchiveFilter,
        id_number_hashes: Sequence[str],
        limit: int,
    ) -> list[ArchiveExportRow]: ...

    async def count_by_status(
        self, *, archive_filter: ArchiveFilter
    ) -> dict[ArchiveStatus, int]: ...

    async def count_by_product(
        self, *, archive_filter: ArchiveFilter
    ) -> list[tuple[int, str, int]]: ...

    async def count_registered_by_month(
        self, *, archive_filter: ArchiveFilter, start: datetime, end: datetime
    ) -> dict[str, int]: ...

    async def count_archived_by_month(
        self, *, archive_filter: ArchiveFilter, start: datetime, end: datetime
    ) -> dict[str, int]: ...

    async def count_by_registrar(
        self, *, archive_filter: ArchiveFilter
    ) -> list[tuple[int, str, int]]: ...


class StatusLogRepository(Protocol):
    async def create(
        self,
        *,
        archive_id: int,
        from_status: ArchiveStatus | None,
        to_status: ArchiveStatus,
        action: StatusAction,
        reason: str | None,
        operator_id: int,
        created_at: datetime,
    ) -> StatusLog: ...

    async def list_by_archive(self, archive_id: int) -> list[StatusLog]: ...

    async def delete_by_archive(self, archive_id: int) -> None: ...


class AuditRepository(Protocol):
    async def record(
        self,
        *,
        user_id: int | None,
        username: str | None,
        action: AuditAction,
        resource_type: AuditResourceType,
        resource_id: str | None,
        result: AuditResult,
        detail: dict[str, Any] | None,
        ip_address: str | None,
        request_id: str | None,
        created_at: datetime | None = None,
    ) -> AuditLog: ...

    async def update_detail(self, audit_id: int, detail: dict[str, Any]) -> None: ...

    async def list_paged(
        self,
        *,
        page: int,
        page_size: int,
        username: str | None = None,
        action: AuditAction | None = None,
        resource_type: AuditResourceType | None = None,
        result: AuditResult | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> Page[AuditLog]: ...

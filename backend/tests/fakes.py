"""测试替身（Fake）：内存仓储与事务会话，供应用层单元测试使用（不触达真实 IO）。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.domain.entities import (
    AuditLog,
    ContractArchive,
    Customer,
    InsuranceProduct,
    Page,
    Permission,
    Policy,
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
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.infrastructure.db.base import utcnow


class FakeSession:
    """只实现事务接口的会话替身。"""

    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.savepoints = 0

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        self.savepoints += 1
        yield


class InMemoryUserRepository:
    def __init__(self) -> None:
        self._users: dict[int, User] = {}
        self.role_ids: dict[int, list[int]] = {}
        # role_id -> role code（供 count_active_admins 判定）
        self.role_code_by_id: dict[int, str] = {}
        self._next_id = 1
        self.raise_integrity_on_create = False

    async def get_by_id(self, user_id: int) -> User | None:
        return self._users.get(user_id)

    async def get_by_username(self, username: str) -> User | None:
        lowered = username.lower()
        for user in self._users.values():
            if user.username.lower() == lowered:
                return user
        return None

    async def get_by_username_exists(self, username: str) -> bool:
        return await self.get_by_username(username) is not None

    async def list_paged(
        self,
        *,
        page: int,
        page_size: int,
        status: UserStatus | None = None,
        keyword: str | None = None,
    ) -> Page[User]:
        users = sorted(self._users.values(), key=lambda user: user.id)
        if status is not None:
            users = [user for user in users if user.status is status]
        if keyword:
            lowered = keyword.lower()
            users = [
                user
                for user in users
                if lowered in user.username.lower() or lowered in user.real_name.lower()
            ]
        start = (page - 1) * page_size
        return Page(
            items=tuple(users[start : start + page_size]),
            total=len(users),
            page=page,
            page_size=page_size,
        )

    async def create(
        self,
        *,
        username: str,
        password_hash: str,
        real_name: str,
        phone: str | None,
        status: UserStatus = UserStatus.PENDING,
        must_change_password: bool = False,
    ) -> User:
        if self.raise_integrity_on_create:
            self.raise_integrity_on_create = False
            raise IntegrityError("INSERT INTO users", {}, Exception("duplicate username"))
        now = utcnow()
        user = User(
            id=self._next_id,
            username=username,
            password_hash=password_hash,
            real_name=real_name,
            phone=phone,
            status=status,
            must_change_password=must_change_password,
            created_at=now,
            updated_at=now,
        )
        self._users[user.id] = user
        self._next_id += 1
        return user

    async def update(self, user: User) -> User:
        self._users[user.id] = user
        return user

    async def set_roles(self, user_id: int, role_ids: Sequence[int]) -> None:
        self.role_ids[user_id] = sorted(dict.fromkeys(role_ids))

    async def count_active_admins(self) -> int:
        count = 0
        for user in self._users.values():
            if user.status is not UserStatus.ACTIVE:
                continue
            assigned = self.role_ids.get(user.id, [])
            if any(self.role_code_by_id.get(role_id) == "admin" for role_id in assigned):
                count += 1
        return count


class InMemoryRoleRepository:
    def __init__(
        self,
        roles: Sequence[Role] = (),
        user_role_ids: dict[int, list[int]] | None = None,
    ) -> None:
        self._roles = {role.id: role for role in roles}
        self._user_role_ids = {
            user_id: list(role_ids) for user_id, role_ids in (user_role_ids or {}).items()
        }

    def set_user_role_ids(self, user_id: int, role_ids: Sequence[int]) -> None:
        self._user_role_ids[user_id] = list(role_ids)

    async def get_by_id(self, role_id: int) -> Role | None:
        return self._roles.get(role_id)

    async def get_by_code(self, code: str) -> Role | None:
        for role in self._roles.values():
            if role.code == code:
                return role
        return None

    async def get_by_ids(self, role_ids: Sequence[int]) -> list[Role]:
        unique = set(role_ids)
        return [self._roles[role_id] for role_id in sorted(unique) if role_id in self._roles]

    async def list_roles_with_permissions(self) -> list[Role]:
        return [self._roles[role_id] for role_id in sorted(self._roles)]

    async def get_roles_for_user(self, user_id: int) -> list[Role]:
        return [
            self._roles[role_id]
            for role_id in self._user_role_ids.get(user_id, [])
            if role_id in self._roles
        ]

    async def replace_role_permissions(
        self, role_id: int, permission_ids: Sequence[int]
    ) -> None:
        role = self._roles[role_id]
        unique = tuple(sorted(dict.fromkeys(int(pid) for pid in permission_ids)))
        self._roles[role_id] = replace(role, permission_ids=unique)


class InMemoryPermissionRepository:
    def __init__(
        self,
        codes_by_user: dict[int, set[str]] | None = None,
        permissions: Sequence[Permission] = (),
    ) -> None:
        self._codes_by_user = codes_by_user or {}
        self._permissions = list(permissions)

    async def list_all(self) -> list[Permission]:
        return sorted(self._permissions, key=lambda p: (p.module, p.sort_order, p.id))

    async def list_by_ids(self, permission_ids: Sequence[int]) -> list[Permission]:
        unique = set(permission_ids)
        return sorted(
            (p for p in self._permissions if p.id in unique), key=lambda p: p.id
        )

    async def get_permission_codes_for_user(self, user_id: int) -> frozenset[str]:
        return frozenset(self._codes_by_user.get(user_id, set()))


class InMemoryAuditRepository:
    def __init__(self) -> None:
        self.records: list[AuditLog] = []
        self._next_id = 1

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
    ) -> AuditLog:
        log = AuditLog(
            id=self._next_id,
            user_id=user_id,
            username=username,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            result=result,
            detail=detail,
            ip_address=ip_address,
            request_id=request_id,
            created_at=created_at or utcnow(),
        )
        self._next_id += 1
        self.records.append(log)
        return log

    async def update_detail(self, audit_id: int, detail: dict[str, Any]) -> None:
        for index, log in enumerate(self.records):
            if log.id == audit_id:
                self.records[index] = replace(log, detail=detail)
                return
        raise DomainError(ErrorCode.NOT_FOUND, "审计记录不存在")


class FakeStorage:
    """内存对象存储替身（实现 domain.storage.Storage），可注入上传/删除失败。"""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.upload_calls: list[str] = []
        self.removed_keys: list[str] = []
        self.fail_upload_on_call: int | None = None
        self.fail_remove: bool = False

    async def upload_file(
        self, object_key: str, file_path: Path, content_type: str
    ) -> None:
        self.upload_calls.append(object_key)
        if (
            self.fail_upload_on_call is not None
            and len(self.upload_calls) == self.fail_upload_on_call
        ):
            raise InfrastructureError("模拟上传失败")
        self.objects[object_key] = (file_path.read_bytes(), content_type)

    def _data(self, object_key: str) -> bytes:
        if object_key not in self.objects:
            raise InfrastructureError("对象不存在")
        return self.objects[object_key][0]

    async def download_to_file(self, object_key: str, dest_path: Path) -> None:
        dest_path.write_bytes(self._data(object_key))

    async def iter_chunks(
        self, object_key: str, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        data = self._data(object_key)
        for offset in range(0, len(data), chunk_size):
            yield data[offset : offset + chunk_size]

    async def remove_object(self, object_key: str) -> None:
        self.removed_keys.append(object_key)
        if self.fail_remove:
            raise InfrastructureError("模拟删除失败")
        self.objects.pop(object_key, None)

    async def object_exists(self, object_key: str) -> bool:
        return object_key in self.objects


class InMemoryCustomerRepository:
    def __init__(self) -> None:
        self._customers: dict[int, Customer] = {}
        self._next_id = 1
        self.raise_integrity_on_create = False

    async def get_by_id(self, customer_id: int) -> Customer | None:
        return self._customers.get(customer_id)

    async def find_by_identity(
        self, id_type: IdType, id_number_hash: str
    ) -> Customer | None:
        for customer in self._customers.values():
            if customer.id_type is id_type and customer.id_number_hash == id_number_hash:
                return customer
        return None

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
    ) -> Customer:
        if self.raise_integrity_on_create:
            self.raise_integrity_on_create = False
            raise IntegrityError("INSERT INTO customers", {}, Exception("duplicate identity"))
        now = utcnow()
        customer = Customer(
            id=self._next_id,
            name=name,
            id_type=id_type,
            id_number_encrypted=id_number_encrypted,
            id_number_hash=id_number_hash,
            id_number_masked=id_number_masked,
            phone=phone,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._customers[customer.id] = customer
        self._next_id += 1
        return customer

    async def search(
        self,
        *,
        keyword: str | None = None,
        id_type: IdType | None = None,
        id_number_hash: str | None = None,
        limit: int = 20,
    ) -> list[Customer]:
        if keyword is None and id_type is None and id_number_hash is None:
            return []
        results = sorted(self._customers.values(), key=lambda c: c.id)
        if keyword:
            lowered = keyword.strip().lower()
            results = [c for c in results if lowered in c.name.lower()]
        if id_type is not None:
            results = [c for c in results if c.id_type is id_type]
        if id_number_hash is not None:
            results = [c for c in results if c.id_number_hash == id_number_hash]
        return results[: max(1, limit)]


class InMemoryInsuranceProductRepository:
    def __init__(self) -> None:
        self._products: dict[int, InsuranceProduct] = {}
        self._next_id = 1

    async def list(self, *, include_disabled: bool = False) -> list[InsuranceProduct]:
        products = sorted(self._products.values(), key=lambda p: p.id)
        if not include_disabled:
            products = [p for p in products if p.status is ProductStatus.ACTIVE]
        return products

    async def get_by_id(self, product_id: int) -> InsuranceProduct | None:
        return self._products.get(product_id)

    async def get_by_code(self, code: str) -> InsuranceProduct | None:
        for product in self._products.values():
            if product.code == code:
                return product
        return None

    async def get_by_name(self, name: str) -> InsuranceProduct | None:
        for product in self._products.values():
            if product.name == name:
                return product
        return None

    async def create(
        self, *, code: str, name: str, status: ProductStatus = ProductStatus.ACTIVE
    ) -> InsuranceProduct:
        now = utcnow()
        product = InsuranceProduct(
            id=self._next_id,
            code=code,
            name=name,
            status=status,
            created_at=now,
            updated_at=now,
        )
        self._products[product.id] = product
        self._next_id += 1
        return product

    async def update(self, product: InsuranceProduct) -> InsuranceProduct:
        if product.id not in self._products:
            raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")
        self._products[product.id] = product
        return product


class InMemoryPolicyRepository:
    def __init__(self) -> None:
        self._policies: dict[int, Policy] = {}
        self._next_id = 1
        self.raise_integrity_on_create = False

    async def get_by_id(self, policy_id: int) -> Policy | None:
        return self._policies.get(policy_id)

    async def get_by_number(self, policy_number: str) -> Policy | None:
        for policy in self._policies.values():
            if policy.policy_number == policy_number:
                return policy
        return None

    async def create(
        self,
        *,
        policy_number: str,
        product_id: int,
        policyholder_id: int,
        insured_id: int,
        effective_date: Any,
        expiry_date: Any,
        remark: str | None,
        created_by: int,
    ) -> Policy:
        if self.raise_integrity_on_create:
            self.raise_integrity_on_create = False
            raise IntegrityError("INSERT INTO policies", {}, Exception("duplicate policy_number"))
        now = utcnow()
        policy = Policy(
            id=self._next_id,
            policy_number=policy_number,
            product_id=product_id,
            policyholder_id=policyholder_id,
            insured_id=insured_id,
            effective_date=effective_date,
            expiry_date=expiry_date,
            remark=remark,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._policies[policy.id] = policy
        self._next_id += 1
        return policy

    async def update(self, policy: Policy) -> Policy:
        if policy.id not in self._policies:
            raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")
        existing = self._policies[policy.id]
        updated = replace(
            existing,
            product_id=policy.product_id,
            effective_date=policy.effective_date,
            expiry_date=policy.expiry_date,
            remark=policy.remark,
            updated_at=utcnow(),
        )
        self._policies[policy.id] = updated
        return updated


class InMemoryArchiveRepository:
    def __init__(self) -> None:
        self._archives: dict[int, ContractArchive] = {}
        self._next_id = 1

    async def get_by_id(self, archive_id: int) -> ContractArchive | None:
        return self._archives.get(archive_id)

    async def get_for_update(self, archive_id: int) -> ContractArchive | None:
        return self._archives.get(archive_id)

    async def list_by_policy(self, policy_id: int) -> list[ContractArchive]:
        items = [a for a in self._archives.values() if a.policy_id == policy_id]
        return sorted(items, key=lambda a: (a.registered_at, a.id), reverse=True)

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
    ) -> ContractArchive:
        now = utcnow()
        archive = ContractArchive(
            id=self._next_id,
            policy_id=policy_id,
            contract_name=contract_name,
            category=category,
            original_filename=original_filename,
            file_ext=file_ext,
            mime_type=mime_type,
            file_size=file_size,
            sha256=sha256,
            object_key=object_key,
            preview_object_key=None,
            status=status,
            registered_by=registered_by,
            registered_at=registered_at,
            archived_at=None,
            remark=remark,
            created_at=now,
            updated_at=now,
        )
        self._archives[archive.id] = archive
        self._next_id += 1
        return archive

    async def update(self, archive: ContractArchive) -> ContractArchive:
        if archive.id not in self._archives:
            raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")
        existing = self._archives[archive.id]
        updated = replace(
            existing,
            contract_name=archive.contract_name,
            category=archive.category,
            preview_object_key=archive.preview_object_key,
            status=archive.status,
            archived_at=archive.archived_at,
            remark=archive.remark,
            updated_at=utcnow(),
        )
        self._archives[archive.id] = updated
        return updated

    async def delete(self, archive_id: int) -> None:
        self._archives.pop(archive_id, None)

    async def exists_archived_for_policy(self, policy_id: int) -> bool:
        return any(
            a.policy_id == policy_id and a.status is ArchiveStatus.ARCHIVED
            for a in self._archives.values()
        )


class InMemoryStatusLogRepository:
    def __init__(self) -> None:
        self._logs: dict[int, StatusLog] = {}
        self._next_id = 1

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
    ) -> StatusLog:
        log = StatusLog(
            id=self._next_id,
            archive_id=archive_id,
            from_status=from_status,
            to_status=to_status,
            action=action,
            reason=reason,
            operator_id=operator_id,
            created_at=created_at,
        )
        self._logs[log.id] = log
        self._next_id += 1
        return log

    async def list_by_archive(self, archive_id: int) -> list[StatusLog]:
        items = [log for log in self._logs.values() if log.archive_id == archive_id]
        return sorted(items, key=lambda log: (log.created_at, log.id), reverse=True)

    async def delete_by_archive(self, archive_id: int) -> None:
        for log_id in [lid for lid, log in self._logs.items() if log.archive_id == archive_id]:
            del self._logs[log_id]

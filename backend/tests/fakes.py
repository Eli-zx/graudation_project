"""测试替身（Fake）：内存仓储与事务会话，供应用层单元测试使用（不触达真实 IO）。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.domain.entities import AuditLog, Page, Permission, Role, User
from app.domain.enums import (
    AuditAction,
    AuditResourceType,
    AuditResult,
    UserStatus,
)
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

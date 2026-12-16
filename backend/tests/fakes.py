"""测试替身（Fake）：内存仓储与事务会话，供应用层单元测试使用（不触达真实 IO）。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.domain.entities import AuditLog, Role, User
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
        self.role_ids[user_id] = list(role_ids)

    async def count_active_admins(self) -> int:
        return 0


class InMemoryRoleRepository:
    def __init__(
        self,
        roles: Sequence[Role] = (),
        user_role_ids: dict[int, list[int]] | None = None,
    ) -> None:
        self._roles = {role.id: role for role in roles}
        self._user_role_ids = user_role_ids or {}

    async def get_roles_for_user(self, user_id: int) -> list[Role]:
        ids = self._user_role_ids.get(user_id, [])
        return [self._roles[role_id] for role_id in ids if role_id in self._roles]


class InMemoryPermissionRepository:
    def __init__(self, codes_by_user: dict[int, set[str]] | None = None) -> None:
        self._codes_by_user = codes_by_user or {}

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

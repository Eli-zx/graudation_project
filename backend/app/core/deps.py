"""FastAPI 依赖：数据库会话、当前用户（Actor）、权限点校验与强制改密门禁。

认证依赖每次请求都重新加载用户状态、角色与权限点（不信任 JWT 中携带的权限），
因此停用账号、调整角色权限在下一次请求立即生效。
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import decode_access_token
from app.domain.entities import Role
from app.domain.enums import RoleCode, UserStatus
from app.domain.errors import AuthError, ErrorCode
from app.infrastructure.db.repositories.role_repo import (
    SqlAlchemyPermissionRepository,
    SqlAlchemyRoleRepository,
)
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository
from app.infrastructure.db.session import get_sessionmaker

# 被强制改密的用户仅可访问这些路径（其余业务路径返回 423 PASSWORD_CHANGE_REQUIRED）
PASSWORD_CHANGE_ALLOWED_PATHS: frozenset[str] = frozenset(
    {
        "/api/v1/auth/me",
        "/api/v1/auth/password",
        "/api/v1/auth/login",
    }
)

_bearer_scheme = HTTPBearer(auto_error=False)

BearerCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)]
AppSettings = Annotated[Settings, Depends(get_settings)]


@dataclass(frozen=True, slots=True)
class Actor:
    """当前请求的操作者上下文。"""

    id: int
    username: str
    real_name: str
    roles: tuple[Role, ...] = ()
    permissions: frozenset[str] = frozenset()
    must_change_password: bool = False
    phone: str | None = None

    @property
    def role_codes(self) -> frozenset[str]:
        return frozenset(role.code for role in self.roles)

    def has_permission(self, code: str) -> bool:
        # admin 角色恒通过（与权限仓储中 admin 返回全部权限点的规则双重保障）
        return code in self.permissions or RoleCode.ADMIN in self.role_codes

    def has_any_permission(self, codes: Sequence[str]) -> bool:
        return any(self.has_permission(code) for code in codes)


async def get_db() -> AsyncIterator[AsyncSession]:
    """每请求一个 AsyncSession；未提交事务在 finally 中回滚，已提交时为空操作。"""
    async with get_sessionmaker()() as session:
        try:
            yield session
        finally:
            await session.rollback()


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    request: Request,
    credentials: BearerCredentials,
    session: DbSession,
    settings: AppSettings,
) -> Actor:
    if credentials is None or not credentials.credentials:
        raise AuthError(ErrorCode.AUTH_REQUIRED)

    claims = decode_access_token(credentials.credentials, secret_key=settings.jwt_secret_key)

    user_repo = SqlAlchemyUserRepository(session)
    user = await user_repo.get_by_id(claims.user_id)
    if user is None:
        raise AuthError(ErrorCode.AUTH_TOKEN_INVALID)
    if user.status is UserStatus.PENDING:
        raise AuthError(ErrorCode.USER_PENDING)
    if user.status is UserStatus.DISABLED:
        raise AuthError(ErrorCode.USER_DISABLED)

    role_repo = SqlAlchemyRoleRepository(session)
    permission_repo = SqlAlchemyPermissionRepository(session)
    roles = tuple(await role_repo.get_roles_for_user(user.id))
    permissions = await permission_repo.get_permission_codes_for_user(user.id)

    # 供 AccessLogMiddleware 记录操作人
    request.state.user_id = user.id

    return Actor(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        roles=roles,
        permissions=permissions,
        must_change_password=user.must_change_password,
        phone=user.phone,
    )


def require_permission(
    *codes: str, any_of: bool = False
) -> Callable[..., Awaitable[Actor]]:
    """路由权限依赖工厂。

    - 强制改密用户访问非白名单路径 → 423 PASSWORD_CHANGE_REQUIRED；
    - 未声明 codes 时只要求已登录；
    - any_of=True 任一权限点满足即可，否则要求全部满足；缺权限 → 403 FORBIDDEN。
    """

    async def dependency(
        request: Request,
        actor: Annotated[Actor, Depends(get_current_user)],
    ) -> Actor:
        if (
            actor.must_change_password
            and request.url.path not in PASSWORD_CHANGE_ALLOWED_PATHS
        ):
            raise AuthError(ErrorCode.PASSWORD_CHANGE_REQUIRED)
        if codes:
            granted = (
                actor.has_any_permission(codes)
                if any_of
                else all(actor.has_permission(code) for code in codes)
            )
            if not granted:
                raise AuthError(ErrorCode.FORBIDDEN)
        return actor

    return dependency

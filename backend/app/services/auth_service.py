"""认证应用服务：注册、登录、当前用户信息、修改密码。

约定：服务层负责事务边界（成功路径 commit；失败审计单独提交），
不依赖 FastAPI 的 Request/Response，只接收纯参数与 Actor DTO。
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.domain.entities import Role, User
from app.domain.enums import (
    AuditAction,
    AuditResourceType,
    AuditResult,
    PermissionCode,
    RoleCode,
    UserStatus,
)
from app.domain.errors import AuthError, DomainError, ErrorCode
from app.domain.identity import validate_password_policy
from app.domain.repositories import (
    AuditRepository,
    PermissionRepository,
    RoleRepository,
    UserRepository,
)

_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,50}$")
_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


@dataclass(frozen=True, slots=True)
class MenuItem:
    key: str
    title: str
    path: str
    permission: str


# 菜单映射（Spec 7.3）：顺序固定，前端按 key 映射图标
MENU_CATALOG: tuple[MenuItem, ...] = (
    MenuItem("archives", "合同档案", "/archives", PermissionCode.ARCHIVE_VIEW.value),
    MenuItem("policies", "保单台账", "/policies", PermissionCode.ARCHIVE_VIEW.value),
    MenuItem("registration", "业务登记", "/registration", PermissionCode.ARCHIVE_CREATE.value),
    MenuItem("stats", "统计看板", "/stats", PermissionCode.STATS_VIEW.value),
    MenuItem("users", "用户管理", "/system/users", PermissionCode.USER_MANAGE.value),
    MenuItem("roles", "角色权限", "/system/roles", PermissionCode.ROLE_MANAGE.value),
    MenuItem("products", "险种字典", "/system/products", PermissionCode.PRODUCT_MANAGE.value),
    MenuItem("audit", "审计日志", "/system/audit", PermissionCode.AUDIT_VIEW.value),
)


@dataclass(frozen=True, slots=True)
class UserProfile:
    id: int
    username: str
    real_name: str
    phone: str | None
    must_change_password: bool
    roles: tuple[Role, ...]
    permissions: tuple[str, ...]
    menus: tuple[MenuItem, ...]


@dataclass(frozen=True, slots=True)
class LoginResult:
    access_token: str
    token_type: str
    must_change_password: bool
    profile: UserProfile


def build_menus(
    permissions: frozenset[str], role_codes: frozenset[str] = frozenset()
) -> tuple[MenuItem, ...]:
    is_admin = RoleCode.ADMIN in role_codes
    return tuple(
        item for item in MENU_CATALOG if is_admin or item.permission in permissions
    )


def _build_profile(
    *,
    user_id: int,
    username: str,
    real_name: str,
    phone: str | None,
    must_change_password: bool,
    roles: Sequence[Role],
    permissions: Iterable[str],
) -> UserProfile:
    role_tuple = tuple(roles)
    permission_set = frozenset(permissions)
    role_codes = frozenset(role.code for role in role_tuple)
    return UserProfile(
        id=user_id,
        username=username,
        real_name=real_name,
        phone=phone,
        must_change_password=must_change_password,
        roles=role_tuple,
        permissions=tuple(sorted(permission_set)),
        menus=build_menus(permission_set, role_codes),
    )


async def register_user(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    audit_repo: AuditRepository,
    username: str,
    password: str,
    real_name: str,
    phone: str | None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> User:
    username = username.strip()
    real_name = real_name.strip()
    phone = phone.strip() if phone else None
    if phone == "":
        phone = None

    errors: list[dict[str, str]] = []
    if not _USERNAME_PATTERN.match(username):
        errors.append(
            {
                "field": "username",
                "message": "用户名须为 3~50 位字母、数字或下划线",
            }
        )
    if not 1 <= len(real_name) <= 50:
        errors.append({"field": "real_name", "message": "姓名长度须为 1~50 个字符"})
    if phone is not None and not _PHONE_PATTERN.match(phone):
        errors.append({"field": "phone", "message": "联系电话格式不正确"})
    if errors:
        raise DomainError(ErrorCode.VALIDATION_ERROR, errors[0]["message"], errors=errors)

    validate_password_policy(password)

    if await user_repo.get_by_username_exists(username):
        raise DomainError(ErrorCode.USERNAME_EXISTS)

    password_hash = await hash_password(password)
    try:
        # 唯一键并发冲突在保存点内回滚并转换为领域错误
        async with session.begin_nested():
            user = await user_repo.create(
                username=username,
                password_hash=password_hash,
                real_name=real_name,
                phone=phone,
                status=UserStatus.PENDING,
                must_change_password=False,
            )
    except IntegrityError as exc:
        raise DomainError(ErrorCode.USERNAME_EXISTS) from exc

    await audit_repo.record(
        user_id=None,
        username=username,
        action=AuditAction.REGISTER,
        resource_type=AuditResourceType.AUTH,
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        detail={"status": UserStatus.PENDING.value},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return user


async def _record_login_failure(
    session: AsyncSession,
    audit_repo: AuditRepository,
    *,
    user: User | None,
    attempted_username: str,
    reason: str,
    ip_address: str | None,
    request_id: str | None,
) -> None:
    await audit_repo.record(
        user_id=user.id if user is not None else None,
        username=attempted_username,
        action=AuditAction.LOGIN_FAILURE,
        resource_type=AuditResourceType.AUTH,
        resource_id=str(user.id) if user is not None else None,
        result=AuditResult.FAILURE,
        detail={"reason": reason},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()


async def login(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    role_repo: RoleRepository,
    permission_repo: PermissionRepository,
    audit_repo: AuditRepository,
    username: str,
    password: str,
    secret_key: str,
    expire_minutes: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> LoginResult:
    attempted_username = username.strip()
    user = await user_repo.get_by_username(attempted_username)
    if user is None:
        # 时序缓解：用户不存在时也执行一次 bcrypt 代价，避免通过响应时间枚举用户名
        await hash_password(password)
        await _record_login_failure(
            session,
            audit_repo,
            user=None,
            attempted_username=attempted_username,
            reason="invalid_credentials",
            ip_address=ip_address,
            request_id=request_id,
        )
        raise AuthError(ErrorCode.AUTH_INVALID_CREDENTIALS)

    if not await verify_password(password, user.password_hash):
        await _record_login_failure(
            session,
            audit_repo,
            user=user,
            attempted_username=attempted_username,
            reason="invalid_credentials",
            ip_address=ip_address,
            request_id=request_id,
        )
        raise AuthError(ErrorCode.AUTH_INVALID_CREDENTIALS)

    # 密码校验通过后再判定账号状态，避免向未知请求泄露账号状态
    if user.status is UserStatus.PENDING:
        await _record_login_failure(
            session,
            audit_repo,
            user=user,
            attempted_username=attempted_username,
            reason="user_pending",
            ip_address=ip_address,
            request_id=request_id,
        )
        raise AuthError(ErrorCode.USER_PENDING)
    if user.status is UserStatus.DISABLED:
        await _record_login_failure(
            session,
            audit_repo,
            user=user,
            attempted_username=attempted_username,
            reason="user_disabled",
            ip_address=ip_address,
            request_id=request_id,
        )
        raise AuthError(ErrorCode.USER_DISABLED)

    roles = tuple(await role_repo.get_roles_for_user(user.id))
    permissions = await permission_repo.get_permission_codes_for_user(user.id)
    token = create_access_token(
        user.id, secret_key=secret_key, expire_minutes=expire_minutes
    )
    profile = _build_profile(
        user_id=user.id,
        username=user.username,
        real_name=user.real_name,
        phone=user.phone,
        must_change_password=user.must_change_password,
        roles=roles,
        permissions=permissions,
    )
    await audit_repo.record(
        user_id=user.id,
        username=user.username,
        action=AuditAction.LOGIN_SUCCESS,
        resource_type=AuditResourceType.AUTH,
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        detail=None,
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return LoginResult(
        access_token=token,
        token_type="bearer",
        must_change_password=user.must_change_password,
        profile=profile,
    )


def get_me(actor: Actor) -> UserProfile:
    return _build_profile(
        user_id=actor.id,
        username=actor.username,
        real_name=actor.real_name,
        phone=actor.phone,
        must_change_password=actor.must_change_password,
        roles=actor.roles,
        permissions=actor.permissions,
    )


async def change_password(
    session: AsyncSession,
    *,
    actor: Actor,
    user_repo: UserRepository,
    audit_repo: AuditRepository,
    old_password: str,
    new_password: str,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> None:
    user = await user_repo.get_by_id(actor.id)
    if user is None:
        raise AuthError(ErrorCode.AUTH_TOKEN_INVALID)

    if not await verify_password(old_password, user.password_hash):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "原密码不正确",
            errors=[{"field": "old_password", "message": "原密码不正确"}],
        )

    if new_password == old_password:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "新密码不能与原密码相同",
            errors=[{"field": "new_password", "message": "新密码不能与原密码相同"}],
        )

    validate_password_policy(new_password)
    new_hash = await hash_password(new_password)

    await user_repo.update(
        replace(user, password_hash=new_hash, must_change_password=False)
    )
    await audit_repo.record(
        user_id=user.id,
        username=user.username,
        action=AuditAction.PASSWORD_CHANGE,
        resource_type=AuditResourceType.USER,
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        detail=None,
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()

"""用户管理应用服务：列表/详情/创建/编辑/审核/重置密码。

业务规则（Spec 7.3）：
- 创建用户：active + must_change_password=True，至少一个有效角色；
- 更新用户：不能停用自己；不能让「启用的管理员」数量归零；启用状态至少一个角色；
- 审核：仅 pending 用户可审核，分配角色并置 active；
- 重置密码：满足密码策略并强制下次登录改密；
- 所有写操作写审计日志并负责事务提交。
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.core.security import hash_password
from app.domain.entities import Page, Role, User
from app.domain.enums import (
    AuditAction,
    AuditResourceType,
    AuditResult,
    RoleCode,
    UserStatus,
)
from app.domain.errors import DomainError, ErrorCode
from app.domain.identity import validate_password_policy
from app.domain.repositories import AuditRepository, RoleRepository, UserRepository

_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{3,50}$")
_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


@dataclass(frozen=True, slots=True)
class UserWithRoles:
    user: User
    roles: tuple[Role, ...]


@dataclass(frozen=True, slots=True)
class UserUpdate:
    real_name: str | None = None
    phone: str | None = None
    clear_phone: bool = False
    role_ids: tuple[int, ...] | None = None
    status: UserStatus | None = None


def _validate_username(username: str) -> str:
    value = username.strip()
    if not _USERNAME_PATTERN.match(value):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "用户名须为 3~50 位字母、数字或下划线",
            errors=[{"field": "username", "message": "用户名须为 3~50 位字母、数字或下划线"}],
        )
    return value


def _validate_real_name(real_name: str) -> str:
    value = real_name.strip()
    if not 1 <= len(value) <= 50:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "姓名长度须为 1~50 个字符",
            errors=[{"field": "real_name", "message": "姓名长度须为 1~50 个字符"}],
        )
    return value


def _normalize_and_validate_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    value = phone.strip()
    if not value:
        return None
    if not _PHONE_PATTERN.match(value):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "联系电话格式不正确",
            errors=[{"field": "phone", "message": "联系电话格式不正确"}],
        )
    return value


async def _load_roles_for_assignment(
    role_repo: RoleRepository, role_ids: Sequence[int]
) -> tuple[Role, ...]:
    unique_ids = list(dict.fromkeys(int(role_id) for role_id in role_ids))
    roles = await role_repo.get_by_ids(unique_ids)
    if len(roles) != len(unique_ids):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "存在无效的角色",
            errors=[{"field": "role_ids", "message": "存在无效的角色"}],
        )
    return tuple(roles)


async def list_users(
    *,
    user_repo: UserRepository,
    role_repo: RoleRepository,
    page: int,
    page_size: int,
    status: UserStatus | None = None,
    keyword: str | None = None,
) -> Page[UserWithRoles]:
    page_data = await user_repo.list_paged(
        page=page, page_size=page_size, status=status, keyword=keyword
    )
    items: list[UserWithRoles] = []
    for user in page_data.items:
        roles = tuple(await role_repo.get_roles_for_user(user.id))
        items.append(UserWithRoles(user=user, roles=roles))
    return Page(
        items=tuple(items),
        total=page_data.total,
        page=page_data.page,
        page_size=page_data.page_size,
    )


async def get_user_detail(
    *, user_repo: UserRepository, role_repo: RoleRepository, user_id: int
) -> UserWithRoles:
    user = await user_repo.get_by_id(user_id)
    if user is None:
        raise DomainError(ErrorCode.NOT_FOUND, "用户不存在")
    roles = tuple(await role_repo.get_roles_for_user(user.id))
    return UserWithRoles(user=user, roles=roles)


async def create_user(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    role_repo: RoleRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    username: str,
    password: str,
    real_name: str,
    phone: str | None,
    role_ids: Sequence[int],
    ip_address: str | None = None,
    request_id: str | None = None,
) -> UserWithRoles:
    username = _validate_username(username)
    real_name = _validate_real_name(real_name)
    phone = _normalize_and_validate_phone(phone)
    validate_password_policy(password)
    if not role_ids:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "至少选择一个角色",
            errors=[{"field": "role_ids", "message": "至少选择一个角色"}],
        )
    roles = await _load_roles_for_assignment(role_repo, role_ids)

    if await user_repo.get_by_username_exists(username):
        raise DomainError(ErrorCode.USERNAME_EXISTS)

    password_hash = await hash_password(password)
    try:
        async with session.begin_nested():
            user = await user_repo.create(
                username=username,
                password_hash=password_hash,
                real_name=real_name,
                phone=phone,
                status=UserStatus.ACTIVE,
                must_change_password=True,
            )
    except IntegrityError as exc:
        raise DomainError(ErrorCode.USERNAME_EXISTS) from exc

    await user_repo.set_roles(user.id, [role.id for role in roles])
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.USER_CREATE,
        resource_type=AuditResourceType.USER,
        resource_id=str(user.id),
        result=AuditResult.SUCCESS,
        detail={
            "role_codes": [role.code for role in roles],
            "must_change_password": True,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return UserWithRoles(user=user, roles=roles)


async def update_user(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    role_repo: RoleRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    user_id: int,
    update: UserUpdate,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> UserWithRoles:
    target = await user_repo.get_by_id(user_id)
    if target is None:
        raise DomainError(ErrorCode.NOT_FOUND, "用户不存在")

    current_roles = tuple(await role_repo.get_roles_for_user(user_id))
    current_role_ids = tuple(sorted(role.id for role in current_roles))

    new_real_name = target.real_name
    if update.real_name is not None:
        new_real_name = _validate_real_name(update.real_name)

    new_phone = target.phone
    if update.phone is not None:
        new_phone = _normalize_and_validate_phone(update.phone)
    elif update.clear_phone:
        new_phone = None

    new_status = update.status if update.status is not None else target.status

    if update.role_ids is not None:
        new_roles = await _load_roles_for_assignment(role_repo, update.role_ids)
        new_role_ids = tuple(sorted(role.id for role in new_roles))
    else:
        new_roles = current_roles
        new_role_ids = current_role_ids

    if new_status is UserStatus.ACTIVE and not new_role_ids:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "启用状态的用户至少需要一个角色",
            errors=[{"field": "role_ids", "message": "启用状态的用户至少需要一个角色"}],
        )

    if update.status is UserStatus.DISABLED and actor.id == user_id:
        raise DomainError(ErrorCode.CANNOT_DISABLE_SELF)

    current_codes = {role.code for role in current_roles}
    new_codes = {role.code for role in new_roles}
    was_active_admin = (
        target.status is UserStatus.ACTIVE and RoleCode.ADMIN in current_codes
    )
    will_be_active_admin = (
        new_status is UserStatus.ACTIVE and RoleCode.ADMIN in new_codes
    )
    if (
        was_active_admin
        and not will_be_active_admin
        and await user_repo.count_active_admins() <= 1
    ):
        raise DomainError(ErrorCode.LAST_ADMIN_PROTECTED)

    updated = await user_repo.update(
        replace(target, real_name=new_real_name, phone=new_phone, status=new_status)
    )
    if new_role_ids != current_role_ids:
        await user_repo.set_roles(user_id, new_role_ids)

    changed: list[str] = []
    if new_real_name != target.real_name:
        changed.append("real_name")
    if new_phone != target.phone:
        changed.append("phone")
    if new_status is not target.status:
        changed.append("status")
    if new_role_ids != current_role_ids:
        changed.append("roles")

    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.USER_UPDATE,
        resource_type=AuditResourceType.USER,
        resource_id=str(user_id),
        result=AuditResult.SUCCESS,
        detail={"changed": changed},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return UserWithRoles(user=updated, roles=new_roles)


async def approve_user(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    role_repo: RoleRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    user_id: int,
    role_ids: Sequence[int],
    ip_address: str | None = None,
    request_id: str | None = None,
) -> UserWithRoles:
    target = await user_repo.get_by_id(user_id)
    if target is None:
        raise DomainError(ErrorCode.NOT_FOUND, "用户不存在")
    if target.status is not UserStatus.PENDING:
        raise DomainError(ErrorCode.USER_NOT_PENDING)
    if not role_ids:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "至少选择一个角色",
            errors=[{"field": "role_ids", "message": "至少选择一个角色"}],
        )
    roles = await _load_roles_for_assignment(role_repo, role_ids)

    updated = await user_repo.update(replace(target, status=UserStatus.ACTIVE))
    await user_repo.set_roles(user_id, [role.id for role in roles])
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.USER_APPROVE,
        resource_type=AuditResourceType.USER,
        resource_id=str(user_id),
        result=AuditResult.SUCCESS,
        detail={
            "role_ids": [role.id for role in roles],
            "role_codes": [role.code for role in roles],
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return UserWithRoles(user=updated, roles=roles)


async def reset_password(
    session: AsyncSession,
    *,
    user_repo: UserRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    user_id: int,
    new_password: str,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> None:
    target = await user_repo.get_by_id(user_id)
    if target is None:
        raise DomainError(ErrorCode.NOT_FOUND, "用户不存在")

    validate_password_policy(new_password)
    new_hash = await hash_password(new_password)
    await user_repo.update(
        replace(target, password_hash=new_hash, must_change_password=True)
    )
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.USER_RESET_PASSWORD,
        resource_type=AuditResourceType.USER,
        resource_id=str(user_id),
        result=AuditResult.SUCCESS,
        detail=None,
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()

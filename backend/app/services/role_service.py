"""角色与权限点应用服务：角色列表（含权限点）、权限点清单、角色权限点全量配置。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.domain.entities import Permission, Role
from app.domain.enums import (
    AuditAction,
    AuditResourceType,
    AuditResult,
    RoleCode,
)
from app.domain.errors import DomainError, ErrorCode
from app.domain.repositories import (
    AuditRepository,
    PermissionRepository,
    RoleRepository,
)


@dataclass(frozen=True, slots=True)
class RoleWithCodes:
    role: Role
    permission_ids: tuple[int, ...]
    permission_codes: tuple[str, ...]


async def list_roles(
    *, role_repo: RoleRepository, permission_repo: PermissionRepository
) -> list[RoleWithCodes]:
    roles = await role_repo.list_roles_with_permissions()
    permissions = await permission_repo.list_all()
    all_ids = tuple(permission.id for permission in permissions)
    all_codes = tuple(permission.code for permission in permissions)
    code_by_id = {permission.id: permission.code for permission in permissions}

    result: list[RoleWithCodes] = []
    for role in roles:
        if role.code == RoleCode.ADMIN.value:
            # 管理员角色固定拥有全部权限点（展示层面同样如此）
            ids, codes = all_ids, all_codes
        else:
            ids = tuple(sorted(role.permission_ids))
            codes = tuple(code_by_id[pid] for pid in ids if pid in code_by_id)
        result.append(RoleWithCodes(role=role, permission_ids=ids, permission_codes=codes))
    return result


async def list_permissions(*, permission_repo: PermissionRepository) -> list[Permission]:
    return await permission_repo.list_all()


async def set_role_permissions(
    session: AsyncSession,
    *,
    role_repo: RoleRepository,
    permission_repo: PermissionRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    role_id: int,
    permission_ids: Sequence[int],
    ip_address: str | None = None,
    request_id: str | None = None,
) -> RoleWithCodes:
    role = await role_repo.get_by_id(role_id)
    if role is None:
        raise DomainError(ErrorCode.NOT_FOUND, "角色不存在")
    if role.code == RoleCode.ADMIN.value:
        raise DomainError(ErrorCode.ADMIN_ROLE_IMMUTABLE)

    unique_ids = list(dict.fromkeys(int(pid) for pid in permission_ids))
    found = await permission_repo.list_by_ids(unique_ids)
    if len(found) != len(unique_ids):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "存在无效的权限点",
            errors=[{"field": "permission_ids", "message": "存在无效的权限点"}],
        )

    all_permissions = await permission_repo.list_all()
    code_by_id = {permission.id: permission.code for permission in all_permissions}
    old_ids = set(role.permission_ids)
    new_ids = set(unique_ids)
    added = sorted(code_by_id[pid] for pid in new_ids - old_ids if pid in code_by_id)
    removed = sorted(code_by_id[pid] for pid in old_ids - new_ids if pid in code_by_id)

    await role_repo.replace_role_permissions(role_id, unique_ids)
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.ROLE_PERMISSIONS_UPDATE,
        resource_type=AuditResourceType.ROLE,
        resource_id=str(role_id),
        result=AuditResult.SUCCESS,
        detail={"added": added, "removed": removed},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()

    updated_role = await role_repo.get_by_id(role_id)
    assert updated_role is not None
    sorted_ids = tuple(sorted(new_ids))
    codes = tuple(code_by_id[pid] for pid in sorted_ids if pid in code_by_id)
    return RoleWithCodes(
        role=updated_role, permission_ids=sorted_ids, permission_codes=codes
    )

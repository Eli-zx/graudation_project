"""角色与角色权限配置接口。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.core.deps import Actor, DbSession, require_permission
from app.domain.enums import PermissionCode
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.role_repo import (
    SqlAlchemyPermissionRepository,
    SqlAlchemyRoleRepository,
)
from app.schemas.common import ok
from app.schemas.role import RoleOut, UpdateRolePermissionsRequest
from app.services import role_service
from app.services.role_service import RoleWithCodes

router = APIRouter(prefix="/roles", tags=["roles"])

# 角色列表：user:manage 或 role:manage 任一即可（用户管理页面分配角色也需要）
RoleReadActor = Annotated[
    Actor,
    Depends(
        require_permission(
            PermissionCode.USER_MANAGE.value,
            PermissionCode.ROLE_MANAGE.value,
            any_of=True,
        )
    ),
]
RoleManageActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ROLE_MANAGE.value))
]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


def _role_out(item: RoleWithCodes) -> RoleOut:
    role = item.role
    return RoleOut(
        id=role.id,
        code=role.code,
        name=role.name,
        description=role.description,
        is_builtin=role.is_builtin,
        permission_ids=list(item.permission_ids),
        permission_codes=list(item.permission_codes),
    )


@router.get("")
async def list_roles(actor: RoleReadActor, session: DbSession) -> dict[str, object]:
    items = await role_service.list_roles(
        role_repo=SqlAlchemyRoleRepository(session),
        permission_repo=SqlAlchemyPermissionRepository(session),
    )
    return ok([_role_out(item).model_dump() for item in items])


@router.put("/{role_id}/permissions")
async def set_role_permissions(
    role_id: int,
    payload: UpdateRolePermissionsRequest,
    request: Request,
    actor: RoleManageActor,
    session: DbSession,
) -> dict[str, object]:
    item = await role_service.set_role_permissions(
        session,
        role_repo=SqlAlchemyRoleRepository(session),
        permission_repo=SqlAlchemyPermissionRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        role_id=role_id,
        permission_ids=payload.permission_ids,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_role_out(item).model_dump())

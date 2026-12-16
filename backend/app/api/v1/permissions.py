"""权限点清单接口（只读）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.deps import Actor, DbSession, require_permission
from app.domain.enums import PermissionCode
from app.infrastructure.db.repositories.role_repo import SqlAlchemyPermissionRepository
from app.schemas.common import ok
from app.schemas.role import PermissionOut
from app.services import role_service

router = APIRouter(prefix="/permissions", tags=["permissions"])

RoleManageActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ROLE_MANAGE.value))
]


@router.get("")
async def list_permissions(actor: RoleManageActor, session: DbSession) -> dict[str, object]:
    permissions = await role_service.list_permissions(
        permission_repo=SqlAlchemyPermissionRepository(session)
    )
    data = [
        PermissionOut(
            id=p.id,
            code=p.code,
            name=p.name,
            module=p.module,
            type=p.type,
            sort_order=p.sort_order,
        ).model_dump()
        for p in permissions
    ]
    return ok(data)

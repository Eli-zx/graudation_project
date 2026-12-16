"""用户管理接口（均需 user:manage 权限点）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.core.deps import Actor, DbSession, require_permission
from app.domain.enums import PermissionCode, UserStatus
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.role_repo import SqlAlchemyRoleRepository
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository
from app.schemas.common import iso_utc, ok
from app.schemas.user import (
    ApproveUserRequest,
    CreateUserRequest,
    ResetPasswordRequest,
    RoleBriefOut,
    UpdateUserRequest,
    UserListOut,
    UserOut,
)
from app.services import user_service
from app.services.user_service import UserUpdate, UserWithRoles

router = APIRouter(prefix="/users", tags=["users"])

UserManageActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.USER_MANAGE.value))
]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


def _user_out(item: UserWithRoles) -> UserOut:
    user = item.user
    return UserOut(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        phone=user.phone,
        status=user.status.value,
        must_change_password=user.must_change_password,
        roles=[RoleBriefOut(id=r.id, code=r.code, name=r.name) for r in item.roles],
        created_at=iso_utc(user.created_at),
        updated_at=iso_utc(user.updated_at),
    )


@router.get("")
async def list_users(
    actor: UserManageActor,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[UserStatus | None, Query(alias="status")] = None,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
) -> dict[str, object]:
    result = await user_service.list_users(
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        page=page,
        page_size=page_size,
        status=status_filter,
        keyword=keyword,
    )
    data = UserListOut(
        items=[_user_out(item) for item in result.items],
        total=result.total,
        page=result.page,
        page_size=result.page_size,
    )
    return ok(data.model_dump())


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: CreateUserRequest,
    request: Request,
    actor: UserManageActor,
    session: DbSession,
) -> dict[str, object]:
    item = await user_service.create_user(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        username=payload.username,
        password=payload.password,
        real_name=payload.real_name,
        phone=payload.phone,
        role_ids=payload.role_ids,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_user_out(item).model_dump())


@router.get("/{user_id}")
async def get_user(
    user_id: int,
    actor: UserManageActor,
    session: DbSession,
) -> dict[str, object]:
    item = await user_service.get_user_detail(
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        user_id=user_id,
    )
    return ok(_user_out(item).model_dump())


@router.put("/{user_id}")
async def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    request: Request,
    actor: UserManageActor,
    session: DbSession,
) -> dict[str, object]:
    provided = payload.model_fields_set
    update = UserUpdate(
        real_name=(
            payload.real_name
            if "real_name" in provided and payload.real_name is not None
            else None
        ),
        phone=payload.phone if "phone" in provided and payload.phone is not None else None,
        clear_phone=("phone" in provided and payload.phone is None),
        role_ids=(
            tuple(payload.role_ids)
            if "role_ids" in provided and payload.role_ids is not None
            else None
        ),
        status=(
            UserStatus(payload.status)
            if "status" in provided and payload.status is not None
            else None
        ),
    )
    item = await user_service.update_user(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        user_id=user_id,
        update=update,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_user_out(item).model_dump())


@router.post("/{user_id}/approve")
async def approve_user(
    user_id: int,
    payload: ApproveUserRequest,
    request: Request,
    actor: UserManageActor,
    session: DbSession,
) -> dict[str, object]:
    item = await user_service.approve_user(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        user_id=user_id,
        role_ids=payload.role_ids,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_user_out(item).model_dump())


@router.post("/{user_id}/reset-password")
async def reset_password(
    user_id: int,
    payload: ResetPasswordRequest,
    request: Request,
    actor: UserManageActor,
    session: DbSession,
) -> dict[str, object]:
    await user_service.reset_password(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        user_id=user_id,
        new_password=payload.new_password,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok({"password_reset": True})

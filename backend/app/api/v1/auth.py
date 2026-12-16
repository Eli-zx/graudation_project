"""认证接口：注册、登录、当前用户信息、修改密码。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.core.deps import Actor, AppSettings, DbSession, get_current_user
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.role_repo import (
    SqlAlchemyPermissionRepository,
    SqlAlchemyRoleRepository,
)
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginDataOut,
    LoginRequest,
    MenuOut,
    RegisterDataOut,
    RegisterRequest,
    RoleOut,
    UserOut,
)
from app.schemas.common import ok
from app.services import auth_service
from app.services.auth_service import UserProfile

router = APIRouter(prefix="/auth", tags=["auth"])

CurrentActor = Annotated[Actor, Depends(get_current_user)]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


def _user_out(profile: UserProfile) -> UserOut:
    return UserOut(
        id=profile.id,
        username=profile.username,
        real_name=profile.real_name,
        phone=profile.phone,
        must_change_password=profile.must_change_password,
        roles=[RoleOut(id=r.id, code=r.code, name=r.name) for r in profile.roles],
        permissions=list(profile.permissions),
        menus=[
            MenuOut(key=m.key, title=m.title, path=m.path, permission=m.permission)
            for m in profile.menus
        ],
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    session: DbSession,
) -> dict[str, object]:
    user = await auth_service.register_user(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        username=payload.username,
        password=payload.password,
        real_name=payload.real_name,
        phone=payload.phone,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    data = RegisterDataOut(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        phone=user.phone,
        status=user.status.value,
    )
    return ok(data.model_dump())


@router.post("/login")
async def login(
    payload: LoginRequest,
    request: Request,
    session: DbSession,
    settings: AppSettings,
) -> dict[str, object]:
    result = await auth_service.login(
        session,
        user_repo=SqlAlchemyUserRepository(session),
        role_repo=SqlAlchemyRoleRepository(session),
        permission_repo=SqlAlchemyPermissionRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        username=payload.username,
        password=payload.password,
        secret_key=settings.jwt_secret_key,
        expire_minutes=settings.jwt_expire_minutes,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    data = LoginDataOut(
        access_token=result.access_token,
        token_type=result.token_type,
        must_change_password=result.must_change_password,
        user=_user_out(result.profile),
    )
    return ok(data.model_dump())


@router.get("/me")
async def me(actor: CurrentActor) -> dict[str, object]:
    profile = auth_service.get_me(actor)
    return ok(_user_out(profile).model_dump())


@router.put("/password")
async def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    actor: CurrentActor,
    session: DbSession,
) -> dict[str, object]:
    await auth_service.change_password(
        session,
        actor=actor,
        user_repo=SqlAlchemyUserRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        old_password=payload.old_password,
        new_password=payload.new_password,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok({"password_changed": True})

"""认证依赖测试：Actor 权限判定、require_permission 门禁、401/403/423 映射。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor, get_current_user, get_db, require_permission
from app.core.exceptions import register_exception_handlers
from app.domain.entities import Role

ArchivesActor = Annotated[Actor, Depends(require_permission("archive:view"))]
AnyPermissionActor = Annotated[
    Actor, Depends(require_permission("stats:view", "archive:view", any_of=True))
]
AllPermissionsActor = Annotated[Actor, Depends(require_permission("p:1", "p:2"))]
LoginOnlyActor = Annotated[Actor, Depends(require_permission())]
CurrentActor = Annotated[Actor, Depends(get_current_user)]


def _role(code: str) -> Role:
    return Role(id=1, code=code, name=code, description=None, is_builtin=True)


def _actor(
    *,
    permissions: tuple[str, ...] = ("archive:view",),
    roles: tuple[Role, ...] = (),
    must_change_password: bool = False,
) -> Actor:
    return Actor(
        id=7,
        username="tester",
        real_name="测试员",
        roles=roles,
        permissions=frozenset(permissions),
        must_change_password=must_change_password,
    )


def _build_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/api/v1/archives")
    async def archives(actor: ArchivesActor) -> dict[str, str]:
        return {"actor": actor.username}

    @app.get("/api/v1/any")
    async def any_route(actor: AnyPermissionActor) -> dict[str, str]:
        return {"actor": actor.username}

    @app.get("/api/v1/all")
    async def all_route(actor: AllPermissionsActor) -> dict[str, str]:
        return {"actor": actor.username}

    @app.get("/api/v1/auth/me")
    async def allowed_me(actor: ArchivesActor) -> dict[str, str]:
        return {"actor": actor.username}

    @app.get("/api/v1/auth/password")
    async def allowed_password(actor: ArchivesActor) -> dict[str, str]:
        return {"actor": actor.username}

    @app.get("/api/v1/login-only")
    async def login_only(actor: LoginOnlyActor) -> dict[str, str]:
        return {"actor": actor.username}

    return app


@pytest.fixture
def app() -> Iterator[FastAPI]:
    app = _build_app()
    holder: dict[str, Actor] = {"actor": _actor()}
    app.dependency_overrides[get_current_user] = lambda: holder["actor"]
    app.state.actor_holder = holder  # type: ignore[attr-defined]
    yield app


async def _get(app: FastAPI, path: str, actor: Actor | None = None) -> httpx.Response:
    if actor is not None:
        app.state.actor_holder["actor"] = actor  # type: ignore[attr-defined]
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


async def test_granted_permission_returns_200(app: FastAPI) -> None:
    response = await _get(app, "/api/v1/archives", _actor())

    assert response.status_code == 200
    assert response.json() == {"actor": "tester"}


async def test_missing_permission_returns_403(app: FastAPI) -> None:
    response = await _get(app, "/api/v1/archives", _actor(permissions=("stats:view",)))

    assert response.status_code == 403
    assert response.json()["code"] == "FORBIDDEN"


async def test_admin_role_bypasses_explicit_permission(app: FastAPI) -> None:
    response = await _get(
        app,
        "/api/v1/archives",
        _actor(permissions=(), roles=(_role("admin"),)),
    )

    assert response.status_code == 200


async def test_any_of_permission(app: FastAPI) -> None:
    ok = await _get(app, "/api/v1/any", _actor(permissions=("stats:view",)))
    denied = await _get(app, "/api/v1/any", _actor(permissions=("other:view",)))

    assert ok.status_code == 200
    assert denied.status_code == 403


async def test_all_permissions_required_by_default(app: FastAPI) -> None:
    partial = await _get(app, "/api/v1/all", _actor(permissions=("p:1",)))
    complete = await _get(app, "/api/v1/all", _actor(permissions=("p:1", "p:2")))

    assert partial.status_code == 403
    assert complete.status_code == 200


async def test_must_change_password_blocks_business_routes_with_423(app: FastAPI) -> None:
    actor = _actor(permissions=("archive:view",), must_change_password=True)

    response = await _get(app, "/api/v1/archives", actor)

    assert response.status_code == 423
    assert response.json()["code"] == "PASSWORD_CHANGE_REQUIRED"


async def test_must_change_password_blocks_even_without_permission_with_423(
    app: FastAPI,
) -> None:
    actor = _actor(permissions=(), must_change_password=True)

    response = await _get(app, "/api/v1/archives", actor)

    assert response.status_code == 423
    assert response.json()["code"] == "PASSWORD_CHANGE_REQUIRED"


@pytest.mark.parametrize("path", ["/api/v1/auth/me", "/api/v1/auth/password"])
async def test_must_change_password_allows_allowlisted_paths(app: FastAPI, path: str) -> None:
    actor = _actor(permissions=("archive:view",), must_change_password=True)

    response = await _get(app, path, actor)

    assert response.status_code == 200


async def test_after_password_change_business_route_accessible(app: FastAPI) -> None:
    blocked = await _get(app, "/api/v1/archives", _actor(must_change_password=True))
    allowed = await _get(app, "/api/v1/archives", _actor(must_change_password=False))

    assert blocked.status_code == 423
    assert allowed.status_code == 200


async def test_no_permission_codes_only_requires_auth(app: FastAPI) -> None:
    response = await _get(app, "/api/v1/login-only", _actor(permissions=()))

    assert response.status_code == 200


def test_actor_has_permission_and_admin_bypass() -> None:
    plain = Actor(id=1, username="u", real_name="用户", permissions=frozenset({"a:b"}))
    admin = Actor(
        id=2,
        username="root",
        real_name="管理员",
        roles=(_role("admin"),),
        permissions=frozenset(),
    )

    assert plain.has_permission("a:b") is True
    assert plain.has_permission("c:d") is False
    assert plain.has_any_permission(["c:d", "a:b"]) is True
    assert admin.has_permission("anything:at-all") is True
    assert admin.role_codes == frozenset({"admin"})


async def test_missing_or_malformed_authorization_returns_401() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/protected")
    async def protected(actor: CurrentActor) -> dict[str, str]:
        return {"actor": actor.username}

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        no_header = await client.get("/protected")
        basic = await client.get("/protected", headers={"Authorization": "Basic abc"})

    assert no_header.status_code == 401
    assert no_header.json()["code"] == "AUTH_REQUIRED"
    assert basic.status_code == 401
    assert basic.json()["code"] == "AUTH_REQUIRED"


async def test_get_db_yields_async_session_without_connecting() -> None:
    generator = get_db()
    session = await anext(generator)

    assert isinstance(session, AsyncSession)
    await generator.aclose()

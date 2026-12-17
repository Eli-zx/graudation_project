"""认证接口集成测试（真实 MySQL 测试库 + 完整 FastAPI 应用）。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token, hash_password
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import RolePermission, UserRole
from app.infrastructure.db.models import User as UserModel

JWT_SECRET = "test-jwt-secret-key-0123456789abcdef"


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _seed_permissions(session: AsyncSession) -> dict[str, PermissionModel]:
    specs = [
        ("archive:view", "合同档案查询", "归档业务", "menu", 1),
        ("archive:create", "业务登记与上传", "归档业务", "menu", 2),
        ("stats:view", "统计看板", "统计", "menu", 1),
        ("user:manage", "用户管理", "系统管理", "menu", 1),
    ]
    rows = {}
    for code, name, module, type_, sort_order in specs:
        row = PermissionModel(
            code=code, name=name, module=module, type=type_, sort_order=sort_order
        )
        session.add(row)
        rows[code] = row
    await session.flush()
    return rows


async def _seed_role(
    session: AsyncSession,
    code: str,
    name: str,
    permissions: Sequence[PermissionModel] = (),
) -> RoleModel:
    role = RoleModel(code=code, name=name, description=None, is_builtin=True)
    session.add(role)
    await session.flush()
    for perm in permissions:
        session.add(RolePermission(role_id=role.id, permission_id=perm.id))
    await session.flush()
    return role


async def _register(
    client: httpx.AsyncClient, username: str = "newuser", password: str = "Abcd1234"
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": password,
            "real_name": "张三",
            "phone": "13800138000",
        },
    )


async def _login(
    client: httpx.AsyncClient, username: str, password: str
) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )


async def _activate_user(session: AsyncSession, username: str, role_id: int | None) -> int:
    user = (
        await session.execute(select(UserModel).where(UserModel.username == username))
    ).scalar_one()
    user.status = "active"
    if role_id is not None:
        session.add(UserRole(user_id=user.id, role_id=role_id))
    await session.commit()
    return int(user.id)


async def test_register_success_persists_pending_user_and_audit(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    response = await _register(client)

    assert response.status_code == 201
    body = response.json()
    assert body["code"] == "OK"
    assert body["data"]["username"] == "newuser"
    assert body["data"]["status"] == "pending"
    assert body["data"]["phone"] == "13800138000"
    assert "password" not in response.text
    assert response.headers["x-request-id"]

    user = (
        await session.execute(select(UserModel).where(UserModel.username == "newuser"))
    ).scalar_one()
    assert user.status == "pending"
    assert user.must_change_password is False
    assert user.password_hash.startswith("$2b$12$")
    assert user.password_hash != "Abcd1234"

    logs = (await session.scalars(select(AuditLogModel))).all()
    assert len(logs) == 1
    assert logs[0].action == "register"
    assert logs[0].result == "success"
    assert logs[0].username == "newuser"
    assert logs[0].detail == {"status": "pending"}
    assert "Abcd1234" not in str(logs[0].detail)


async def test_register_phone_blank_becomes_none(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "nophone",
            "password": "Abcd1234",
            "real_name": "李四",
            "phone": "   ",
        },
    )

    assert response.status_code == 201
    assert response.json()["data"]["phone"] is None


async def test_register_duplicate_and_validation_errors(
    client: httpx.AsyncClient,
) -> None:
    first = await _register(client, username="dupuser")
    assert first.status_code == 201

    duplicate = await _register(client, username="dupuser")
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "USERNAME_EXISTS"

    weak_password = await _register(client, username="weakuser", password="12345678")
    assert weak_password.status_code == 400
    weak_body = weak_password.json()
    assert weak_body["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "password" for e in weak_body["errors"])

    bad_username = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "bad name",
            "password": "Abcd1234",
            "real_name": "张三",
        },
    )
    assert bad_username.status_code == 400
    assert bad_username.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "username" for e in bad_username.json()["errors"])

    bad_phone = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "badphone",
            "password": "Abcd1234",
            "real_name": "张三",
            "phone": "12ab",
        },
    )
    assert bad_phone.status_code == 400
    assert bad_phone.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "phone" for e in bad_phone.json()["errors"])


async def test_login_lifecycle_pending_then_active(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    perms = await _seed_permissions(session)
    business = await _seed_role(
        session,
        "business",
        "业务人员",
        [perms["archive:view"], perms["archive:create"], perms["stats:view"]],
    )
    await session.commit()
    await _register(client)
    user_id = (
        await session.execute(select(UserModel.id).where(UserModel.username == "newuser"))
    ).scalar_one()

    pending = await _login(client, "newuser", "Abcd1234")
    assert pending.status_code == 403
    assert pending.json()["code"] == "USER_PENDING"

    wrong = await _login(client, "newuser", "WrongPass1")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "AUTH_INVALID_CREDENTIALS"

    unknown = await _login(client, "ghost", "Whatever1")
    assert unknown.status_code == 401
    assert unknown.json()["code"] == "AUTH_INVALID_CREDENTIALS"

    await _activate_user(session, "newuser", business.id)

    success = await _login(client, "newuser", "Abcd1234")
    assert success.status_code == 200
    data = success.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["must_change_password"] is False
    assert data["access_token"]
    claims = decode_access_token(data["access_token"], secret_key=JWT_SECRET)
    assert claims.user_id == user_id
    assert data["user"]["username"] == "newuser"
    assert data["user"]["real_name"] == "张三"
    assert data["user"]["phone"] == "13800138000"
    assert [r["code"] for r in data["user"]["roles"]] == ["business"]
    assert set(data["user"]["permissions"]) == {
        "archive:view",
        "archive:create",
        "stats:view",
    }
    assert [m["key"] for m in data["user"]["menus"]] == [
        "archives",
        "policies",
        "registration",
        "stats",
    ]
    assert data["user"]["menus"][0] == {
        "key": "archives",
        "title": "合同档案",
        "path": "/archives",
        "permission": "archive:view",
    }

    logs = (await session.scalars(select(AuditLogModel).order_by(AuditLogModel.id))).all()
    actions = [log.action for log in logs]
    assert actions.count("login_failure") == 3
    assert actions.count("login_success") == 1
    for log in logs:
        assert "Abcd1234" not in str(log.detail)
        assert "WrongPass1" not in str(log.detail)


async def test_me_auth_errors_and_disabled_user_immediate_effect(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    perms = await _seed_permissions(session)
    business = await _seed_role(session, "business", "业务人员", [perms["archive:view"]])
    await session.commit()
    await _register(client)
    await _activate_user(session, "newuser", business.id)
    login = await _login(client, "newuser", "Abcd1234")
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    profile = me.json()["data"]
    assert profile["username"] == "newuser"
    assert profile["phone"] == "13800138000"
    assert profile["permissions"] == ["archive:view"]
    assert [m["key"] for m in profile["menus"]] == ["archives", "policies"]
    assert profile["must_change_password"] is False

    missing = await client.get("/api/v1/auth/me")
    assert missing.status_code == 401
    assert missing.json()["code"] == "AUTH_REQUIRED"

    malformed = await client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-token"}
    )
    assert malformed.status_code == 401
    assert malformed.json()["code"] == "AUTH_TOKEN_INVALID"

    tampered = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}x"}
    )
    assert tampered.status_code == 401
    assert tampered.json()["code"] == "AUTH_TOKEN_INVALID"

    # 停用后旧 token 在下一请求立即失效
    user = (
        await session.execute(select(UserModel).where(UserModel.username == "newuser"))
    ).scalar_one()
    user.status = "disabled"
    await session.commit()

    disabled = await client.get("/api/v1/auth/me", headers=headers)
    assert disabled.status_code == 403
    assert disabled.json()["code"] == "USER_DISABLED"


async def test_change_password_flow(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    perms = await _seed_permissions(session)
    business = await _seed_role(session, "business", "业务人员", [perms["archive:view"]])
    user = UserModel(
        username="expired",
        password_hash=await hash_password("OldPass123"),
        real_name="王五",
        phone=None,
        status="active",
        must_change_password=True,
    )
    session.add(user)
    await session.flush()
    session.add(UserRole(user_id=user.id, role_id=business.id))
    await session.commit()

    login = await _login(client, "expired", "OldPass123")
    assert login.status_code == 200
    assert login.json()["data"]["must_change_password"] is True
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    wrong_old = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"old_password": "WrongOld1", "new_password": "NewPass456"},
    )
    assert wrong_old.status_code == 400
    assert wrong_old.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "old_password" for e in wrong_old.json()["errors"])

    weak_new = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"old_password": "OldPass123", "new_password": "abcdefgh"},
    )
    assert weak_new.status_code == 400
    assert any(e["field"] == "password" for e in weak_new.json()["errors"])

    same_new = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"old_password": "OldPass123", "new_password": "OldPass123"},
    )
    assert same_new.status_code == 400
    assert any(e["field"] == "new_password" for e in same_new.json()["errors"])

    changed = await client.put(
        "/api/v1/auth/password",
        headers=headers,
        json={"old_password": "OldPass123", "new_password": "NewPass456"},
    )
    assert changed.status_code == 200
    assert changed.json()["data"] == {"password_changed": True}

    await session.refresh(user)
    assert user.must_change_password is False

    old_login = await _login(client, "expired", "OldPass123")
    assert old_login.status_code == 401
    new_login = await _login(client, "expired", "NewPass456")
    assert new_login.status_code == 200
    assert new_login.json()["data"]["must_change_password"] is False

    logs = (await session.scalars(select(AuditLogModel))).all()
    assert any(
        log.action == "password_change" and log.result == "success" for log in logs
    )


async def test_admin_role_login_returns_all_menus(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    perms = await _seed_permissions(session)
    # admin 角色故意不挂 role_permissions：仓储层规则仍应返回全部权限点
    admin_role = await _seed_role(session, "admin", "管理员")
    await session.commit()
    admin = UserModel(
        username="root",
        password_hash=await hash_password("RootPass123"),
        real_name="管理员",
        phone=None,
        status="active",
        must_change_password=False,
    )
    session.add(admin)
    await session.flush()
    session.add(UserRole(user_id=admin.id, role_id=admin_role.id))
    await session.commit()

    response = await _login(client, "root", "RootPass123")

    assert response.status_code == 200
    data = response.json()["data"]
    assert set(data["user"]["permissions"]) == set(perms)
    assert [m["key"] for m in data["user"]["menus"]] == [
        "archives",
        "policies",
        "registration",
        "stats",
        "users",
        "roles",
        "products",
        "audit",
    ]

"""用户管理与角色权限接口集成测试（真实 MySQL 测试库 + 种子数据）。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.seed import seed_all

ADMIN_PASSWORD = "TestAdmin#2026"
_BUSINESS_CODES = {
    "archive:view",
    "archive:create",
    "archive:update",
    "archive:status",
    "archive:delete",
    "file:preview",
    "file:download",
    "stats:view",
    "stats:export",
}


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def sessionmaker(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
async def client() -> AsyncIterator[httpx.AsyncClient]:
    from app.main import create_app

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _role_ids(sessionmaker: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    async with sessionmaker() as session:
        rows = (await session.scalars(select(RoleModel))).all()
        return {row.code: row.id for row in rows}


async def _permission_ids(
    sessionmaker: async_sessionmaker[AsyncSession],
) -> dict[str, int]:
    async with sessionmaker() as session:
        rows = (await session.scalars(select(PermissionModel))).all()
        return {row.code: row.id for row in rows}


async def _seed_and_login_admin(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> tuple[dict[str, str], int]:
    await seed_all(sessionmaker, settings)
    async with sessionmaker() as session:
        admin = (
            await session.execute(select(UserModel).where(UserModel.username == "admin"))
        ).scalar_one()
        admin.must_change_password = False
        admin_id = int(admin.id)
        await session.commit()
    login = await client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": ADMIN_PASSWORD}
    )
    assert login.status_code == 200
    token = login.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}, admin_id


async def _mark_password_changed(
    sessionmaker: async_sessionmaker[AsyncSession], username: str
) -> None:
    async with sessionmaker() as session:
        user = (
            await session.execute(select(UserModel).where(UserModel.username == username))
        ).scalar_one()
        user.must_change_password = False
        await session.commit()


async def _create_staff(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    *,
    username: str = "staff1",
    password: str = "InitPass123",
    role_ids: list[int],
) -> dict[str, object]:
    response = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": username,
            "password": password,
            "real_name": "员工一号",
            "phone": "13800001111",
            "role_ids": role_ids,
        },
    )
    assert response.status_code == 201, response.text
    data: dict[str, object] = response.json()["data"]
    return data


async def test_list_users_pagination_filters_and_auth(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    bob = await _create_staff(
        client, headers, username="bob", role_ids=[roles["business"]]
    )
    await _create_staff(client, headers, username="carol", role_ids=[roles["claims"]])
    register = await client.post(
        "/api/v1/auth/register",
        json={
            "username": "dave",
            "password": "Abcd1234",
            "real_name": "待审核用户",
        },
    )
    assert register.status_code == 201

    listing = await client.get("/api/v1/users", headers=headers)
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert data["total"] == 4
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert len(data["items"]) == 4
    assert "password_hash" not in listing.text
    assert "$2b$" not in listing.text
    assert all(item["created_at"].endswith("Z") for item in data["items"])
    bob_item = next(item for item in data["items"] if item["username"] == "bob")
    assert [role["code"] for role in bob_item["roles"]] == ["business"]
    assert bob_item["status"] == "active"
    assert bob_item["must_change_password"] is True

    pending = await client.get("/api/v1/users?status=pending", headers=headers)
    assert pending.status_code == 200
    assert pending.json()["data"]["total"] == 1
    assert pending.json()["data"]["items"][0]["username"] == "dave"

    by_keyword = await client.get("/api/v1/users?keyword=bo", headers=headers)
    assert [item["username"] for item in by_keyword.json()["data"]["items"]] == ["bob"]

    page1 = await client.get("/api/v1/users?page=1&page_size=2", headers=headers)
    page2 = await client.get("/api/v1/users?page=2&page_size=2", headers=headers)
    assert len(page1.json()["data"]["items"]) == 2
    assert page1.json()["data"]["total"] == 4
    assert len(page2.json()["data"]["items"]) == 2
    assert {i["username"] for i in page1.json()["data"]["items"]} != {
        i["username"] for i in page2.json()["data"]["items"]
    }

    bad_page_size = await client.get("/api/v1/users?page_size=101", headers=headers)
    assert bad_page_size.status_code == 400
    assert bad_page_size.json()["code"] == "VALIDATION_ERROR"
    bad_status = await client.get("/api/v1/users?status=weird", headers=headers)
    assert bad_status.status_code == 400
    assert bad_status.json()["code"] == "VALIDATION_ERROR"

    detail = await client.get(f"/api/v1/users/{bob['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["username"] == "bob"
    missing = await client.get("/api/v1/users/999999", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    no_auth = await client.get("/api/v1/users")
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "AUTH_REQUIRED"

    # 普通业务用户无 user:manage → 403
    await _create_staff(
        client, headers, username="worker", role_ids=[roles["business"]]
    )
    await _mark_password_changed(sessionmaker, "worker")
    worker_login = await client.post(
        "/api/v1/auth/login", json={"username": "worker", "password": "InitPass123"}
    )
    worker_token = worker_login.json()["data"]["access_token"]
    forbidden = await client.get(
        "/api/v1/users", headers={"Authorization": f"Bearer {worker_token}"}
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"


async def test_create_user_flow_and_errors(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)

    created = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": "newstaff",
            "password": "InitPass123",
            "real_name": "新员工",
            "phone": "13800001111",
            "role_ids": [roles["claims"], roles["business"]],
        },
    )
    assert created.status_code == 201
    data = created.json()["data"]
    assert data["status"] == "active"
    assert data["must_change_password"] is True
    assert [role["code"] for role in data["roles"]] == ["business", "claims"]

    duplicate = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": "newstaff",
            "password": "InitPass123",
            "real_name": "重复",
            "role_ids": [roles["business"]],
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "USERNAME_EXISTS"

    weak = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": "weakuser",
            "password": "12345678",
            "real_name": "弱密码",
            "role_ids": [roles["business"]],
        },
    )
    assert weak.status_code == 400
    assert any(e["field"] == "password" for e in weak.json()["errors"])

    bad_role = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": "badrole",
            "password": "InitPass123",
            "real_name": "角色无效",
            "role_ids": [999999],
        },
    )
    assert bad_role.status_code == 400
    assert bad_role.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "role_ids" for e in bad_role.json()["errors"])

    empty_roles = await client.post(
        "/api/v1/users",
        headers=headers,
        json={
            "username": "noroles",
            "password": "InitPass123",
            "real_name": "无角色",
            "role_ids": [],
        },
    )
    assert empty_roles.status_code == 400
    assert any(e["field"] == "role_ids" for e in empty_roles.json()["errors"])

    # 新用户使用初始密码登录 → 必须改密 → 改密后生效
    first_login = await client.post(
        "/api/v1/auth/login", json={"username": "newstaff", "password": "InitPass123"}
    )
    assert first_login.status_code == 200
    assert first_login.json()["data"]["must_change_password"] is True
    token = first_login.json()["data"]["access_token"]
    changed = await client.put(
        "/api/v1/auth/password",
        headers={"Authorization": f"Bearer {token}"},
        json={"old_password": "InitPass123", "new_password": "StaffPass456"},
    )
    assert changed.status_code == 200
    old_login = await client.post(
        "/api/v1/auth/login", json={"username": "newstaff", "password": "InitPass123"}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"username": "newstaff", "password": "StaffPass456"}
    )
    assert new_login.status_code == 200
    assert new_login.json()["data"]["must_change_password"] is False


async def test_approve_user_flow(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    register = await client.post(
        "/api/v1/auth/register",
        json={"username": "pending1", "password": "Abcd1234", "real_name": "待审核"},
    )
    user_id = register.json()["data"]["id"]

    pending_login = await client.post(
        "/api/v1/auth/login", json={"username": "pending1", "password": "Abcd1234"}
    )
    assert pending_login.status_code == 403
    assert pending_login.json()["code"] == "USER_PENDING"

    empty_roles = await client.post(
        f"/api/v1/users/{user_id}/approve",
        headers=headers,
        json={"role_ids": []},
    )
    assert empty_roles.status_code == 400
    assert any(e["field"] == "role_ids" for e in empty_roles.json()["errors"])

    approved = await client.post(
        f"/api/v1/users/{user_id}/approve",
        headers=headers,
        json={"role_ids": [roles["service"]]},
    )
    assert approved.status_code == 200
    data = approved.json()["data"]
    assert data["status"] == "active"
    assert [role["code"] for role in data["roles"]] == ["service"]

    again = await client.post(
        f"/api/v1/users/{user_id}/approve",
        headers=headers,
        json={"role_ids": [roles["service"]]},
    )
    assert again.status_code == 409
    assert again.json()["code"] == "USER_NOT_PENDING"

    missing = await client.post(
        "/api/v1/users/999999/approve",
        headers=headers,
        json={"role_ids": [roles["service"]]},
    )
    assert missing.status_code == 404

    login = await client.post(
        "/api/v1/auth/login", json={"username": "pending1", "password": "Abcd1234"}
    )
    assert login.status_code == 200
    user_data = login.json()["data"]["user"]
    assert [role["code"] for role in user_data["roles"]] == ["service"]
    assert set(user_data["permissions"]) == {"archive:view", "file:preview", "file:download"}
    assert [menu["key"] for menu in user_data["menus"]] == ["archives", "policies"]


async def test_update_user_rules_api(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, admin_id = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    target = await _create_staff(
        client, headers, username="target1", role_ids=[roles["business"]]
    )
    target_id = target["id"]

    renamed = await client.put(
        f"/api/v1/users/{target_id}",
        headers=headers,
        json={"real_name": "改名后", "phone": "13900002222"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["real_name"] == "改名后"
    assert renamed.json()["data"]["phone"] == "13900002222"
    assert renamed.json()["data"]["must_change_password"] is True
    assert [role["code"] for role in renamed.json()["data"]["roles"]] == ["business"]

    cleared = await client.put(
        f"/api/v1/users/{target_id}", headers=headers, json={"phone": ""}
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["phone"] is None

    empty_roles_active = await client.put(
        f"/api/v1/users/{target_id}", headers=headers, json={"role_ids": []}
    )
    assert empty_roles_active.status_code == 400
    assert empty_roles_active.json()["code"] == "VALIDATION_ERROR"
    assert any(
        e["field"] == "role_ids" for e in empty_roles_active.json()["errors"]
    )

    disabled = await client.put(
        f"/api/v1/users/{target_id}",
        headers=headers,
        json={"role_ids": [], "status": "disabled"},
    )
    assert disabled.status_code == 200
    assert disabled.json()["data"]["status"] == "disabled"
    assert disabled.json()["data"]["roles"] == []

    disabled_login = await client.post(
        "/api/v1/auth/login", json={"username": "target1", "password": "InitPass123"}
    )
    assert disabled_login.status_code == 403
    assert disabled_login.json()["code"] == "USER_DISABLED"

    self_disable = await client.put(
        f"/api/v1/users/{admin_id}", headers=headers, json={"status": "disabled"}
    )
    assert self_disable.status_code == 409
    assert self_disable.json()["code"] == "CANNOT_DISABLE_SELF"

    self_demote = await client.put(
        f"/api/v1/users/{admin_id}",
        headers=headers,
        json={"role_ids": [roles["business"]]},
    )
    assert self_demote.status_code == 409
    assert self_demote.json()["code"] == "LAST_ADMIN_PROTECTED"

    bad_status = await client.put(
        f"/api/v1/users/{target_id}", headers=headers, json={"status": "pending"}
    )
    assert bad_status.status_code == 400
    assert any(e["field"] == "status" for e in bad_status.json()["errors"])

    missing = await client.put(
        "/api/v1/users/999999", headers=headers, json={"real_name": "无此人"}
    )
    assert missing.status_code == 404


async def test_reset_password_api(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    target = await _create_staff(
        client, headers, username="resetme", role_ids=[roles["business"]]
    )
    user_id = target["id"]

    weak = await client.post(
        f"/api/v1/users/{user_id}/reset-password",
        headers=headers,
        json={"new_password": "12345678"},
    )
    assert weak.status_code == 400
    assert any(e["field"] == "password" for e in weak.json()["errors"])

    reset = await client.post(
        f"/api/v1/users/{user_id}/reset-password",
        headers=headers,
        json={"new_password": "ResetPass456"},
    )
    assert reset.status_code == 200
    assert reset.json()["data"] == {"password_reset": True}

    old_login = await client.post(
        "/api/v1/auth/login", json={"username": "resetme", "password": "InitPass123"}
    )
    assert old_login.status_code == 401
    new_login = await client.post(
        "/api/v1/auth/login", json={"username": "resetme", "password": "ResetPass456"}
    )
    assert new_login.status_code == 200
    assert new_login.json()["data"]["must_change_password"] is True

    missing = await client.post(
        "/api/v1/users/999999/reset-password",
        headers=headers,
        json={"new_password": "ResetPass456"},
    )
    assert missing.status_code == 404


async def test_role_permissions_config_and_immediate_effect(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    perms = await _permission_ids(sessionmaker)

    permission_resp = await client.get("/api/v1/permissions", headers=headers)
    assert permission_resp.status_code == 200
    permission_list = permission_resp.json()["data"]
    assert len(permission_list) == 13
    assert {item["code"] for item in permission_list} >= {"archive:view", "role:manage"}

    roles_resp = await client.get("/api/v1/roles", headers=headers)
    assert roles_resp.status_code == 200
    role_list = roles_resp.json()["data"]
    assert [item["code"] for item in role_list] == ["business", "claims", "service", "admin"]
    by_code = {item["code"]: item for item in role_list}
    assert set(by_code["business"]["permission_codes"]) == _BUSINESS_CODES
    assert len(by_code["admin"]["permission_ids"]) == 13
    assert len(by_code["admin"]["permission_codes"]) == 13

    # 业务用户登录后权限随角色配置即时变化
    await _create_staff(
        client, headers, username="staff1", role_ids=[roles["business"]]
    )
    await _mark_password_changed(sessionmaker, "staff1")
    staff_login = await client.post(
        "/api/v1/auth/login", json={"username": "staff1", "password": "InitPass123"}
    )
    staff_headers = {
        "Authorization": f"Bearer {staff_login.json()['data']['access_token']}"
    }
    before = await client.get("/api/v1/auth/me", headers=staff_headers)
    assert "archive:create" in before.json()["data"]["permissions"]
    assert [m["key"] for m in before.json()["data"]["menus"]] == [
        "archives",
        "policies",
        "registration",
        "stats",
    ]

    updated = await client.put(
        f"/api/v1/roles/{roles['business']}/permissions",
        headers=headers,
        json={
            "permission_ids": [perms["archive:view"], perms["stats:view"]]
        },
    )
    assert updated.status_code == 200
    updated_data = updated.json()["data"]
    assert set(updated_data["permission_codes"]) == {"archive:view", "stats:view"}
    assert set(updated_data["permission_ids"]) == {
        perms["archive:view"],
        perms["stats:view"],
    }

    after = await client.get("/api/v1/auth/me", headers=staff_headers)
    assert set(after.json()["data"]["permissions"]) == {"archive:view", "stats:view"}
    assert [m["key"] for m in after.json()["data"]["menus"]] == ["archives", "policies", "stats"]

    invalid_perm = await client.put(
        f"/api/v1/roles/{roles['business']}/permissions",
        headers=headers,
        json={"permission_ids": [999999]},
    )
    assert invalid_perm.status_code == 400
    assert any(e["field"] == "permission_ids" for e in invalid_perm.json()["errors"])

    admin_immutable = await client.put(
        f"/api/v1/roles/{roles['admin']}/permissions",
        headers=headers,
        json={"permission_ids": [perms["archive:view"]]},
    )
    assert admin_immutable.status_code == 409
    assert admin_immutable.json()["code"] == "ADMIN_ROLE_IMMUTABLE"

    missing_role = await client.put(
        "/api/v1/roles/999999/permissions",
        headers=headers,
        json={"permission_ids": []},
    )
    assert missing_role.status_code == 404

    cleared = await client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=headers,
        json={"permission_ids": []},
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["permission_ids"] == []
    assert cleared.json()["data"]["permission_codes"] == []

    staff_permissions = await client.get("/api/v1/permissions", headers=staff_headers)
    assert staff_permissions.status_code == 403
    staff_roles = await client.get("/api/v1/roles", headers=staff_headers)
    assert staff_roles.status_code == 403


async def test_audit_trail_for_user_and_role_operations(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    headers, _ = await _seed_and_login_admin(client, sessionmaker, settings)
    roles = await _role_ids(sessionmaker)
    perms = await _permission_ids(sessionmaker)

    created = await _create_staff(
        client, headers, username="audit1", role_ids=[roles["business"]]
    )
    register = await client.post(
        "/api/v1/auth/register",
        json={"username": "audit2", "password": "Abcd1234", "real_name": "待审核"},
    )
    approve_id = register.json()["data"]["id"]
    await client.post(
        f"/api/v1/users/{approve_id}/approve",
        headers=headers,
        json={"role_ids": [roles["claims"]]},
    )
    await client.post(
        f"/api/v1/users/{created['id']}/reset-password",
        headers=headers,
        json={"new_password": "ResetPass456"},
    )
    await client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=headers,
        json={"permission_ids": [perms["archive:view"], perms["stats:view"]]},
    )
    await client.put(
        f"/api/v1/users/{created['id']}",
        headers=headers,
        json={"real_name": "审计改名"},
    )

    async with sessionmaker() as session:
        logs = (
            await session.scalars(select(AuditLogModel).order_by(AuditLogModel.id))
        ).all()

    by_action = {log.action: log for log in logs}
    for action in (
        "user_create",
        "user_approve",
        "user_reset_password",
        "role_permissions_update",
        "user_update",
    ):
        assert action in by_action
        assert by_action[action].result == "success"
        assert by_action[action].username == "admin"

    assert by_action["user_reset_password"].detail is None
    assert by_action["role_permissions_update"].detail == {
        "added": ["stats:view"],
        "removed": ["file:download", "file:preview"],
    }
    assert by_action["user_update"].detail == {"changed": ["real_name"]}
    serialized = str([(log.detail, log.username) for log in logs])
    assert "InitPass123" not in serialized
    assert "ResetPass456" not in serialized
    assert "Abcd1234" not in serialized

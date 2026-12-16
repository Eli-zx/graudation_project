"""审计日志查询接口集成测试（真实 MySQL 测试库）。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.seed import seed_all
from tests.fakes import FakeStorage

ADMIN_PASSWORD = "TestAdmin#2026"

EXPECTED_ITEM_FIELDS = {
    "id",
    "user_id",
    "username",
    "action",
    "resource_type",
    "resource_id",
    "result",
    "detail",
    "ip_address",
    "request_id",
    "created_at",
}


@dataclass
class Ctx:
    client: httpx.AsyncClient
    headers: dict[str, str]
    admin_id: int
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings
    storage: FakeStorage


@dataclass
class Dataset:
    ctx: Ctx
    total: int
    register_log_id: int
    login_failure_log_id: int


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def sessionmaker(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture
async def ctx(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings
) -> AsyncIterator[Ctx]:
    from app.api.v1.deps import get_storage
    from app.main import create_app

    storage = FakeStorage()
    app = create_app()
    app.dependency_overrides[get_storage] = lambda: storage
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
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
        headers = {"Authorization": f"Bearer {login.json()['data']['access_token']}"}
        yield Ctx(
            client=client,
            headers=headers,
            admin_id=admin_id,
            sessionmaker=sessionmaker,
            settings=settings,
            storage=storage,
        )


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


async def _create_staff_login(
    ctx: Ctx, *, username: str, role_code: str, password: str = "StaffPass123"
) -> dict[str, str]:
    roles = await _role_ids(ctx.sessionmaker)
    created = await ctx.client.post(
        "/api/v1/users",
        headers=ctx.headers,
        json={
            "username": username,
            "password": password,
            "real_name": f"用户{username}",
            "role_ids": [roles[role_code]],
        },
    )
    assert created.status_code == 201, created.text
    async with ctx.sessionmaker() as session:
        user = (
            await session.execute(select(UserModel).where(UserModel.username == username))
        ).scalar_one()
        user.must_change_password = False
        await session.commit()
    login = await ctx.client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['data']['access_token']}"}


async def _build_dataset(ctx: Ctx) -> Dataset:
    # 1) 注册（待审核）
    register = await ctx.client.post(
        "/api/v1/auth/register",
        json={"username": "newstaff", "password": "Abcd1234", "real_name": "新员工"},
    )
    assert register.status_code == 201
    # 2) 错误密码登录（失败审计，匿名/未知用户）
    failed_login = await ctx.client.post(
        "/api/v1/auth/login", json={"username": "ghost", "password": "WrongPass1"}
    )
    assert failed_login.status_code == 401
    # 3) 管理员创建用户
    roles = await _role_ids(ctx.sessionmaker)
    created = await ctx.client.post(
        "/api/v1/users",
        headers=ctx.headers,
        json={
            "username": "audited",
            "password": "InitPass123",
            "real_name": "被审计用户",
            "role_ids": [roles["business"]],
        },
    )
    assert created.status_code == 201
    audited_id = int(created.json()["data"]["id"])
    # 4) 审核通过待注册用户
    approve_id = int(register.json()["data"]["id"])
    approved = await ctx.client.post(
        f"/api/v1/users/{approve_id}/approve",
        headers=ctx.headers,
        json={"role_ids": [roles["claims"]]},
    )
    assert approved.status_code == 200
    # 5) 重置密码
    reset = await ctx.client.post(
        f"/api/v1/users/{audited_id}/reset-password",
        headers=ctx.headers,
        json={"new_password": "ResetPass456"},
    )
    assert reset.status_code == 200
    # 6) 新增险种
    product = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "AUDIT_PROD", "name": "审计测试险种"},
    )
    assert product.status_code == 201
    # 7) 调整角色权限
    permissions = await _permission_ids(ctx.sessionmaker)
    role_update = await ctx.client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=ctx.headers,
        json={
            "permission_ids": [
                permissions["archive:view"],
                permissions["file:preview"],
                permissions["file:download"],
            ]
        },
    )
    assert role_update.status_code == 200

    # 将两条审计记录时间改为固定历史时间，便于日期范围断言
    async with ctx.sessionmaker() as session:
        register_log = (
            await session.execute(
                select(AuditLogModel).where(AuditLogModel.action == "register")
            )
        ).scalar_one()
        register_log.created_at = datetime(2026, 1, 15, 10, 0, 0)
        login_failure_log = (
            await session.execute(
                select(AuditLogModel).where(AuditLogModel.action == "login_failure")
            )
        ).scalar_one()
        login_failure_log.created_at = datetime(2026, 2, 15, 9, 0, 0)
        await session.commit()
        total = int(
            await session.scalar(select(func.count()).select_from(AuditLogModel)) or 0
        )
        register_log_id = int(register_log.id)
        login_failure_log_id = int(login_failure_log.id)

    return Dataset(
        ctx=ctx,
        total=total,
        register_log_id=register_log_id,
        login_failure_log_id=login_failure_log_id,
    )


async def _audit(
    ctx: Ctx, headers: dict[str, str] | None = None, **params: object
) -> httpx.Response:
    return await ctx.client.get(
        "/api/v1/audit-logs", headers=headers or ctx.headers, params=params
    )


def _ids(response: httpx.Response) -> list[int]:
    data = response.json()["data"]
    return [item["id"] for item in data["items"]]


async def test_audit_log_list_filters_ordering_and_pagination(ctx: Ctx) -> None:
    ds = await _build_dataset(ctx)

    listing = await _audit(ctx)
    assert listing.status_code == 200
    data = listing.json()["data"]
    assert data["total"] == ds.total
    assert data["page"] == 1 and data["page_size"] == 20
    assert len(data["items"]) == ds.total
    first = data["items"][0]
    assert set(first) == EXPECTED_ITEM_FIELDS
    assert first["created_at"].endswith("Z")
    assert first["request_id"]
    assert first["action"] == "role_permissions_update"

    # 排序：created_at DESC, id DESC
    async with ctx.sessionmaker() as session:
        rows = (await session.scalars(select(AuditLogModel))).all()
    expected_order = [
        row.id
        for row in sorted(rows, key=lambda r: (r.created_at, r.id), reverse=True)
    ]
    assert _ids(listing) == expected_order

    # 不泄露密码
    assert "InitPass123" not in listing.text
    assert "ResetPass456" not in listing.text
    assert "Abcd1234" not in listing.text
    assert "$2b$" not in listing.text

    # 用户名包含匹配
    admin_logs = await _audit(ctx, username="admin")
    assert admin_logs.status_code == 200
    admin_items = admin_logs.json()["data"]["items"]
    assert admin_items
    assert all("admin" in (item["username"] or "") for item in admin_items)
    assert all(item["user_id"] == ctx.admin_id for item in admin_items)

    ghost = await _audit(ctx, username="ghost")
    assert _ids(ghost) == [ds.login_failure_log_id]
    assert ghost.json()["data"]["items"][0]["result"] == "failure"

    # 动作 / 资源类型 / 结果
    register_logs = await _audit(ctx, action="register")
    assert _ids(register_logs) == [ds.register_log_id]
    register_item = register_logs.json()["data"]["items"][0]
    assert register_item["username"] == "newstaff"
    assert register_item["resource_type"] == "auth"
    assert register_item["user_id"] is None

    user_logs = await _audit(ctx, resource_type="user")
    user_actions = {item["action"] for item in user_logs.json()["data"]["items"]}
    assert {"user_create", "user_approve", "user_reset_password"} <= user_actions
    assert all(item["resource_type"] == "user" for item in user_logs.json()["data"]["items"])

    failures = await _audit(ctx, result="failure")
    assert _ids(failures) == [ds.login_failure_log_id]

    combined = await _audit(ctx, action="login_success", username="admin")
    combined_items = combined.json()["data"]["items"]
    assert len(combined_items) == 1
    assert combined_items[0]["result"] == "success"

    # 时间范围（纯日期含当日边界）
    january = await _audit(ctx, date_from="2026-01-01", date_to="2026-01-31")
    assert _ids(january) == [ds.register_log_id]
    february_day = await _audit(ctx, date_from="2026-02-15", date_to="2026-02-15")
    assert _ids(february_day) == [ds.login_failure_log_id]
    from_march = await _audit(ctx, date_from="2026-03-01")
    assert ds.register_log_id not in _ids(from_march)
    assert ds.login_failure_log_id not in _ids(from_march)

    # 分页
    page1 = await _audit(ctx, page=1, page_size=2)
    page2 = await _audit(ctx, page=2, page_size=2)
    assert len(page1.json()["data"]["items"]) == 2
    assert page1.json()["data"]["total"] == ds.total
    assert _ids(page1) == expected_order[:2]
    assert _ids(page2) == expected_order[2:4]
    last_page = (ds.total + 1) // 2
    last = await _audit(ctx, page=last_page, page_size=2)
    assert len(last.json()["data"]["items"]) in {1, 2}
    empty = await _audit(ctx, page=1000, page_size=2)
    assert empty.json()["data"]["items"] == []

    # 非法参数
    for params, field in [
        ({"action": "not_an_action"}, "action"),
        ({"resource_type": "not_a_type"}, "resource_type"),
        ({"result": "maybe"}, "result"),
        ({"date_from": "bad-date"}, "date_from"),
    ]:
        bad = await _audit(ctx, **params)
        assert bad.status_code == 400
        assert bad.json()["code"] == "VALIDATION_ERROR"
        assert bad.json()["errors"][0]["field"] == field
    assert (await _audit(ctx, page_size=101)).status_code == 400
    assert (await _audit(ctx, page=0)).status_code == 400


async def test_audit_log_permissions_and_detail_no_sensitive_data(ctx: Ctx) -> None:
    await _build_dataset(ctx)

    no_auth = await ctx.client.get("/api/v1/audit-logs")
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "AUTH_REQUIRED"

    claims_headers = await _create_staff_login(
        ctx, username="auditclaims", role_code="claims"
    )
    forbidden = await _audit(ctx, headers=claims_headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    # 给理赔角色追加 audit:view → 同一 token 下一请求立即生效
    roles = await _role_ids(ctx.sessionmaker)
    permissions = await _permission_ids(ctx.sessionmaker)
    granted = await ctx.client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=ctx.headers,
        json={
            "permission_ids": [
                permissions["archive:view"],
                permissions["audit:view"],
            ]
        },
    )
    assert granted.status_code == 200
    allowed = await _audit(ctx, headers=claims_headers)
    assert allowed.status_code == 200
    assert allowed.json()["data"]["total"] >= 1

    # 业务角色默认无 audit:view
    biz_headers = await _create_staff_login(
        ctx, username="auditbiz", role_code="business"
    )
    biz_forbidden = await _audit(ctx, headers=biz_headers)
    assert biz_forbidden.status_code == 403

    # 审计 detail 不包含密码与哈希
    user_create = await _audit(ctx, action="user_create")
    assert user_create.status_code == 200
    entry = user_create.json()["data"]["items"][0]
    assert entry["detail"] == {
        "role_codes": ["business"],
        "must_change_password": True,
    }
    assert "InitPass123" not in user_create.text
    assert "$2b$" not in user_create.text
    # 重置密码审计 detail 为空
    reset_logs = await _audit(ctx, action="user_reset_password")
    assert reset_logs.json()["data"]["items"][0]["detail"] is None
    # 总数一致性
    async with ctx.sessionmaker() as session:
        total = int(
            await session.scalar(select(func.count()).select_from(AuditLogModel)) or 0
        )
    all_logs = await _audit(ctx, page_size=100)
    assert all_logs.json()["data"]["total"] == total

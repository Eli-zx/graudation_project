"""归档检索与登记人选项接口集成测试（真实 MySQL 测试库）。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.models import ContractArchive as ContractArchiveModel
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.seed import seed_all
from tests.fakes import FakeStorage

ADMIN_PASSWORD = "TestAdmin#2026"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

EXPECTED_LIST_FIELDS = {
    "id",
    "policy_number",
    "contract_name",
    "category",
    "file_ext",
    "file_size",
    "status",
    "policyholder_name",
    "insured_name",
    "product_name",
    "registered_by_name",
    "registered_at",
    "archived_at",
    "can_preview",
    "can_download",
}


@dataclass
class Ctx:
    client: httpx.AsyncClient
    admin_headers: dict[str, str]
    admin_id: int
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings
    storage: FakeStorage


@dataclass
class Dataset:
    ctx: Ctx
    biz_headers: dict[str, str]
    biz_user_id: int
    a1: int
    a2: int
    a3: int
    a4: int
    a5: int
    products: dict[str, int]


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
            admin_headers=headers,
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


async def _create_user_login(
    ctx: Ctx,
    *,
    username: str,
    role_code: str,
    password: str = "StaffPass123",
) -> tuple[int, dict[str, str]]:
    roles = await _role_ids(ctx.sessionmaker)
    created = await ctx.client.post(
        "/api/v1/users",
        headers=ctx.admin_headers,
        json={
            "username": username,
            "password": password,
            "real_name": f"用户{username}",
            "role_ids": [roles[role_code]],
        },
    )
    assert created.status_code == 201, created.text
    user_id = int(created.json()["data"]["id"])
    async with ctx.sessionmaker() as session:
        user = await session.get(UserModel, user_id)
        assert user is not None
        user.must_change_password = False
        await session.commit()
    login = await ctx.client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert login.status_code == 200
    return user_id, {"Authorization": f"Bearer {login.json()['data']['access_token']}"}


def _customer(
    name: str,
    *,
    id_type: str = "id_card",
    id_number: str,
    phone: str | None = None,
) -> dict[str, object]:
    return {"name": name, "id_type": id_type, "id_number": id_number, "phone": phone}


async def _create_policy(
    ctx: Ctx,
    headers: dict[str, str],
    *,
    policy_number: str,
    product_id: int,
    policyholder: dict[str, object],
    insured: dict[str, object],
) -> int:
    created = await ctx.client.post(
        "/api/v1/policies/register",
        headers=headers,
        json={
            "policy_number": policy_number,
            "product_id": product_id,
            "effective_date": "2026-01-01",
            "expiry_date": "2027-01-01",
            "policyholder": policyholder,
            "insured": insured,
        },
    )
    assert created.status_code == 201, created.text
    policy_id: int = created.json()["data"]["id"]
    return policy_id


async def _upload_one(
    ctx: Ctx,
    headers: dict[str, str],
    policy_id: int,
    *,
    filename: str,
    content: bytes,
    content_type: str,
    contract_name: str,
    category: str,
) -> int:
    metadata = json.dumps(
        [{"contract_name": contract_name, "category": category}], ensure_ascii=False
    )
    response = await ctx.client.post(
        f"/api/v1/policies/{policy_id}/archives",
        headers=headers,
        data={"metadata": metadata},
        files=[("files", (filename, content, content_type))],
    )
    assert response.status_code == 201, response.text
    archive_id: int = response.json()["data"][0]["id"]
    return archive_id


async def _set_times(
    ctx: Ctx, archive_id: int, registered_at: datetime, archived_at: datetime | None
) -> None:
    async with ctx.sessionmaker() as session:
        row = await session.get(ContractArchiveModel, archive_id)
        assert row is not None
        row.registered_at = registered_at
        row.archived_at = archived_at
        await session.commit()


async def _build_dataset(ctx: Ctx) -> Dataset:
    biz_user_id, biz_headers = await _create_user_login(
        ctx, username="bizuser", role_code="business"
    )
    products_resp = await ctx.client.get(
        "/api/v1/products?include_disabled=true", headers=ctx.admin_headers
    )
    products = {item["code"]: int(item["id"]) for item in products_resp.json()["data"]}

    p_alpha_1 = await _create_policy(
        ctx,
        ctx.admin_headers,
        policy_number="P-ALPHA-001",
        product_id=products["TERM_LIFE"],
        policyholder=_customer(
            "张三", id_number="360102199001011234", phone="13800138000"
        ),
        insured=_customer(
            "李四",
            id_type="credit_code",
            id_number="91110000MA01234567",
        ),
    )
    p_alpha_2 = await _create_policy(
        ctx,
        ctx.admin_headers,
        policy_number="P-ALPHA-002",
        product_id=products["MEDICAL"],
        policyholder=_customer("张三丰", id_number="11010119900101123x"),
        insured=_customer("王五", id_type="passport", id_number="E12345678"),
    )
    p_beta_3 = await _create_policy(
        ctx,
        ctx.admin_headers,
        policy_number="P-BETA-003",
        product_id=products["ACCIDENT"],
        policyholder=_customer("赵六", id_number="360102198801011234"),
        insured=_customer("赵六", id_number="360102198801011234"),
    )

    a1 = await _upload_one(
        ctx, ctx.admin_headers, p_alpha_1,
        filename="a1.pdf", content=PDF_BYTES, content_type="application/pdf",
        contract_name="主合同甲", category="main_contract",
    )
    assert (
        await ctx.client.post(
            f"/api/v1/archives/{a1}/status",
            headers=ctx.admin_headers,
            json={"action": "archive"},
        )
    ).status_code == 200

    a2 = await _upload_one(
        ctx, biz_headers, p_alpha_1,
        filename="a2.png", content=PNG_BYTES, content_type="image/png",
        contract_name="批单乙", category="endorsement",
    )
    assert (
        await ctx.client.post(
            f"/api/v1/archives/{a2}/status",
            headers=biz_headers,
            json={"action": "return_correction", "reason": "资料不全"},
        )
    ).status_code == 200

    a3 = await _upload_one(
        ctx, ctx.admin_headers, p_alpha_2,
        filename="a3.pdf", content=PDF_BYTES, content_type="application/pdf",
        contract_name="主合同丙", category="main_contract",
    )

    a4 = await _upload_one(
        ctx, biz_headers, p_beta_3,
        filename="a4.png", content=PNG_BYTES, content_type="image/png",
        contract_name="附件丁_50%", category="attachment",
    )
    assert (
        await ctx.client.post(
            f"/api/v1/archives/{a4}/status",
            headers=biz_headers,
            json={"action": "void", "reason": "作废处理"},
        )
    ).status_code == 200

    a5 = await _upload_one(
        ctx, ctx.admin_headers, p_beta_3,
        filename="a5.pdf", content=PDF_BYTES, content_type="application/pdf",
        contract_name="影像戊", category="image",
    )
    assert (
        await ctx.client.post(
            f"/api/v1/archives/{a5}/status",
            headers=ctx.admin_headers,
            json={"action": "archive"},
        )
    ).status_code == 200

    await _set_times(ctx, a1, datetime(2026, 1, 15, 10, 0, 0), datetime(2026, 1, 20, 9, 0, 0))
    await _set_times(ctx, a2, datetime(2026, 2, 10, 8, 30, 0), None)
    await _set_times(ctx, a3, datetime(2026, 2, 15, 12, 0, 0), None)
    await _set_times(ctx, a4, datetime(2026, 3, 1, 9, 0, 0), None)
    await _set_times(ctx, a5, datetime(2026, 3, 5, 11, 0, 0), datetime(2026, 3, 10, 16, 0, 0))

    return Dataset(
        ctx=ctx,
        biz_headers=biz_headers,
        biz_user_id=biz_user_id,
        a1=a1,
        a2=a2,
        a3=a3,
        a4=a4,
        a5=a5,
        products=products,
    )


async def _search(
    ctx: Ctx,
    headers: dict[str, str] | None = None,
    **params: object,
) -> httpx.Response:
    return await ctx.client.get(
        "/api/v1/archives", headers=headers or ctx.admin_headers, params=params
    )


def _ids(response: httpx.Response) -> list[int]:
    data = response.json()["data"]
    return [item["id"] for item in data["items"]]


async def test_search_filters_fields_and_validation(ctx: Ctx) -> None:
    ds = await _build_dataset(ctx)
    a1, a2, a3, a4, a5 = ds.a1, ds.a2, ds.a3, ds.a4, ds.a5

    default = await _search(ctx)
    assert default.status_code == 200
    body = default.json()["data"]
    assert body["total"] == 5
    assert body["page"] == 1 and body["page_size"] == 20
    assert _ids(default) == [a5, a4, a3, a2, a1]
    first = body["items"][0]
    assert set(first) == EXPECTED_LIST_FIELDS
    assert first == {
        "id": a5,
        "policy_number": "P-BETA-003",
        "contract_name": "影像戊",
        "category": "image",
        "file_ext": "pdf",
        "file_size": len(PDF_BYTES),
        "status": "archived",
        "policyholder_name": "赵六",
        "insured_name": "赵六",
        "product_name": "意外险",
        "registered_by_name": "系统管理员",
        "registered_at": "2026-03-05T11:00:00Z",
        "archived_at": "2026-03-10T16:00:00Z",
        "can_preview": True,
        "can_download": True,
    }
    assert "object_key" not in default.text
    assert "360102199001011234" not in default.text

    # 保单编号精确 / 模糊
    assert _ids(await _search(ctx, policy_number="P-ALPHA-001")) == [a2, a1]
    assert _ids(await _search(ctx, policy_number="P-ALPHA")) == []
    assert _ids(await _search(ctx, policy_number="P-ALPHA", policy_number_mode="fuzzy")) == [
        a3,
        a2,
        a1,
    ]
    assert _ids(await _search(ctx, policy_number="alpha", policy_number_mode="fuzzy")) == [
        a3,
        a2,
        a1,
    ]
    assert _ids(
        await _search(ctx, policy_number="alpha-001", policy_number_mode="fuzzy")
    ) == [a2, a1]
    bad_mode = await _search(ctx, policy_number_mode="regex")
    assert bad_mode.status_code == 400
    assert bad_mode.json()["errors"][0]["field"] == "policy_number_mode"

    # 合同名称包含 + LIKE 通配符转义
    assert _ids(await _search(ctx, contract_name="主合同")) == [a3, a1]
    assert _ids(await _search(ctx, contract_name="50%")) == [a4]
    assert _ids(await _search(ctx, contract_name="%")) == [a4]
    assert _ids(await _search(ctx, contract_name="_")) == [a4]

    # 险种
    assert _ids(await _search(ctx, product_id=ds.products["TERM_LIFE"])) == [a2, a1]
    assert _ids(await _search(ctx, product_id=ds.products["MEDICAL"])) == [a3]
    assert _ids(await _search(ctx, product_id=ds.products["ACCIDENT"])) == [a5, a4]

    # 投保人/被保险人姓名
    assert _ids(await _search(ctx, policyholder_name="张")) == [a3, a2, a1]
    assert _ids(await _search(ctx, policyholder_name="三丰")) == [a3]
    assert _ids(await _search(ctx, insured_name="李四")) == [a2, a1]
    assert _ids(await _search(ctx, insured_name="王五")) == [a3]
    assert _ids(await _search(ctx, insured_name="赵六")) == [a5, a4]

    # 证件号完整精确（摘要匹配，覆盖空白与大小写规范化）
    assert _ids(await _search(ctx, id_number="360102199001011234")) == [a2, a1]
    assert _ids(await _search(ctx, id_number=" 360102 199001011234 ")) == [a2, a1]
    assert _ids(await _search(ctx, id_number="11010119900101123x")) == [a3]
    assert _ids(await _search(ctx, id_number="e12345678")) == [a3]
    assert _ids(await _search(ctx, id_number="999999199001011234")) == []

    # 状态多选
    assert _ids(await _search(ctx, status="pending_archive")) == [a3]
    assert _ids(await _search(ctx, status="pending_correction,voided")) == [a4, a2]
    bad_status = await _search(ctx, status="archived,weird")
    assert bad_status.status_code == 400
    assert bad_status.json()["errors"][0]["field"] == "status"

    # 登记人
    assert _ids(await _search(ctx, registered_by=ctx.admin_id)) == [a5, a3, a1]
    assert _ids(await _search(ctx, registered_by=ds.biz_user_id)) == [a4, a2]

    # 登记时间范围（含边界；纯日期 to 取当日 23:59:59）
    assert _ids(await _search(ctx, registered_from="2026-02-01")) == [a5, a4, a3, a2]
    assert (
        _ids(
            await _search(
                ctx,
                registered_from="2026-02-01T08:30:00Z",
                registered_to="2026-02-15T12:00:00Z",
            )
        )
        == [a3, a2]
    )
    assert _ids(await _search(ctx, registered_to="2026-01-15")) == [a1]
    assert _ids(await _search(ctx, registered_from="2026-01-15T10:00:01Z")) == [
        a5,
        a4,
        a3,
        a2,
    ]

    # 归档时间范围
    assert (
        _ids(await _search(ctx, archived_from="2026-01-01", archived_to="2026-01-31"))
        == [a1]
    )
    assert _ids(await _search(ctx, archived_from="2026-03-01")) == [a5]

    # 组合条件
    assert (
        _ids(
            await _search(
                ctx,
                product_id=ds.products["TERM_LIFE"],
                status="archived",
                policyholder_name="张三",
            )
        )
        == [a1]
    )
    assert (
        _ids(
            await _search(
                ctx,
                policy_number="alpha",
                policy_number_mode="fuzzy",
                status="pending_archive",
            )
        )
        == [a3]
    )
    assert (
        _ids(
            await _search(
                ctx, id_number="360102199001011234", contract_name="批单"
            )
        )
        == [a2]
    )

    # 参数校验
    bad_date = await _search(ctx, registered_from="not-a-date")
    assert bad_date.status_code == 400
    assert bad_date.json()["errors"][0]["field"] == "registered_from"
    bad_sort = await _search(ctx, sort_by="contract_name")
    assert bad_sort.status_code == 400
    assert bad_sort.json()["errors"][0]["field"] == "sort_by"
    bad_order = await _search(ctx, sort_order="up")
    assert bad_order.status_code == 400
    assert bad_order.json()["errors"][0]["field"] == "sort_order"


async def test_search_sorting_and_pagination(ctx: Ctx) -> None:
    ds = await _build_dataset(ctx)
    a1, a2, a3, a4, a5 = ds.a1, ds.a2, ds.a3, ds.a4, ds.a5

    assert _ids(await _search(ctx, sort_by="registered_at", sort_order="asc")) == [
        a1, a2, a3, a4, a5,
    ]
    assert _ids(await _search(ctx, sort_by="registered_at", sort_order="desc")) == [
        a5, a4, a3, a2, a1,
    ]
    # MySQL：DESC 时 NULL 排最后，ASC 时 NULL 排最前；空 archived_at 组内按 id DESC
    assert _ids(await _search(ctx, sort_by="archived_at", sort_order="desc")) == [
        a5, a1, a4, a3, a2,
    ]
    assert _ids(await _search(ctx, sort_by="archived_at", sort_order="asc")) == [
        a4, a3, a2, a1, a5,
    ]

    page1 = await _search(ctx, page=1, page_size=2)
    page2 = await _search(ctx, page=2, page_size=2)
    page3 = await _search(ctx, page=3, page_size=2)
    page4 = await _search(ctx, page=4, page_size=2)
    assert _ids(page1) == [a5, a4]
    assert page1.json()["data"]["total"] == 5
    assert page1.json()["data"]["page_size"] == 2
    assert _ids(page2) == [a3, a2]
    assert _ids(page3) == [a1]
    assert _ids(page4) == []
    assert page4.json()["data"]["total"] == 5

    bad_size = await _search(ctx, page_size=101)
    assert bad_size.status_code == 400
    assert bad_size.json()["code"] == "VALIDATION_ERROR"
    bad_page = await _search(ctx, page=0)
    assert bad_page.status_code == 400


async def test_search_permissions_and_registrars(ctx: Ctx) -> None:
    ds = await _build_dataset(ctx)

    no_auth = await ctx.client.get("/api/v1/archives")
    assert no_auth.status_code == 401
    assert no_auth.json()["code"] == "AUTH_REQUIRED"
    no_auth_registrars = await ctx.client.get("/api/v1/archives/registrars")
    assert no_auth_registrars.status_code == 401

    claims_user_id, claims_headers = await _create_user_login(
        ctx, username="claimsuser", role_code="claims"
    )
    # 理赔角色默认只读检索（archive:view + file:preview + file:download）
    claims_search = await _search(ctx, headers=claims_headers)
    assert claims_search.status_code == 200
    claims_items = claims_search.json()["data"]["items"]
    assert len(claims_items) == 5
    assert all(item["can_preview"] is True for item in claims_items)
    assert all(item["can_download"] is True for item in claims_items)

    permissions = await _permission_ids(ctx.sessionmaker)
    roles = await _role_ids(ctx.sessionmaker)
    # 仅保留 archive:view → can_preview/can_download 立即变为 False
    revoked = await ctx.client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=ctx.admin_headers,
        json={"permission_ids": [permissions["archive:view"]]},
    )
    assert revoked.status_code == 200
    readonly = await _search(ctx, headers=claims_headers)
    assert readonly.status_code == 200
    assert all(item["can_preview"] is False for item in readonly.json()["data"]["items"])
    assert all(item["can_download"] is False for item in readonly.json()["data"]["items"])

    registrars_as_claims = await ctx.client.get(
        "/api/v1/archives/registrars", headers=claims_headers
    )
    assert registrars_as_claims.status_code == 200
    assert registrars_as_claims.json()["data"] == [
        {"user_id": ctx.admin_id, "real_name": "系统管理员"},
        {"user_id": ds.biz_user_id, "real_name": "用户bizuser"},
    ]

    # 收回 archive:view → 检索与登记人选项均 403
    cleared = await ctx.client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=ctx.admin_headers,
        json={"permission_ids": []},
    )
    assert cleared.status_code == 200
    forbidden_search = await _search(ctx, headers=claims_headers)
    assert forbidden_search.status_code == 403
    assert forbidden_search.json()["code"] == "FORBIDDEN"
    forbidden_registrars = await ctx.client.get(
        "/api/v1/archives/registrars", headers=claims_headers
    )
    assert forbidden_registrars.status_code == 403

    # 登记人去重（admin 登记 3 份档案只出现一次；claims 未登记不出现）
    registrars = await ctx.client.get(
        "/api/v1/archives/registrars", headers=ctx.admin_headers
    )
    assert registrars.status_code == 200
    data = registrars.json()["data"]
    assert data == [
        {"user_id": ctx.admin_id, "real_name": "系统管理员"},
        {"user_id": ds.biz_user_id, "real_name": "用户bizuser"},
    ]
    assert all(item["user_id"] != claims_user_id for item in data)

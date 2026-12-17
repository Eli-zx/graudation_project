"""险种字典、客户搜索与保单登记/查询/修改接口集成测试。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.domain.enums import ArchiveStatus, FileCategory
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import ContractArchive as ArchiveModel
from app.infrastructure.db.models import Customer as CustomerModel
from app.infrastructure.db.models import User as UserModel
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.seed import seed_all

ADMIN_PASSWORD = "TestAdmin#2026"
HOLDER_ID_NUMBER = "360102199001011234"
MASKED_ID_CARD = "360***********1234"


@dataclass
class Ctx:
    client: httpx.AsyncClient
    headers: dict[str, str]
    admin_id: int
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings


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


async def _seed_and_login_admin(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> Ctx:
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
    return Ctx(
        client=client,
        headers={"Authorization": f"Bearer {token}"},
        admin_id=admin_id,
        sessionmaker=sessionmaker,
        settings=settings,
    )


async def _role_ids(sessionmaker: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    from app.infrastructure.db.models import Role as RoleModel

    async with sessionmaker() as session:
        rows = (await session.scalars(select(RoleModel))).all()
        return {row.code: row.id for row in rows}


async def _create_user_with_role(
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
    # 跳过强制改密以便测试业务权限返回 403 而不是 423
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


async def _products_by_code(ctx: Ctx) -> dict[str, dict[str, object]]:
    resp = await ctx.client.get(
        "/api/v1/products?include_disabled=true", headers=ctx.headers
    )
    assert resp.status_code == 200
    return {item["code"]: item for item in resp.json()["data"]}


def _inline_customer(
    name: str = "张三",
    *,
    id_type: str = "id_card",
    id_number: str = HOLDER_ID_NUMBER,
    phone: str | None = "13800138000",
) -> dict[str, object]:
    return {"name": name, "id_type": id_type, "id_number": id_number, "phone": phone}


def _register_payload(
    policy_number: str,
    product_id: int,
    *,
    policyholder: dict[str, object] | None = None,
    insured: dict[str, object] | None = None,
    effective_date: str = "2026-01-01",
    expiry_date: str = "2027-01-01",
    remark: str | None = None,
) -> dict[str, object]:
    return {
        "policy_number": policy_number,
        "product_id": product_id,
        "effective_date": effective_date,
        "expiry_date": expiry_date,
        "remark": remark,
        "policyholder": (
            policyholder if policyholder is not None else _inline_customer("张三")
        ),
        "insured": (
            insured
            if insured is not None
            else _inline_customer(
                "李四",
                id_type="credit_code",
                id_number="91110000MA01234567",
                phone="13900139000",
            )
        ),
    }


async def _audit_actions(ctx: Ctx) -> list[AuditLogModel]:
    async with ctx.sessionmaker() as session:
        return list(
            (await session.scalars(select(AuditLogModel).order_by(AuditLogModel.id))).all()
        )


async def test_products_api_crud_and_permissions(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    ctx = await _seed_and_login_admin(client, sessionmaker, settings)

    products = await ctx.client.get("/api/v1/products", headers=ctx.headers)
    assert products.status_code == 200
    data = products.json()["data"]
    assert len(data) == 5
    assert all(item["status"] == "active" for item in data)
    assert all(item["created_at"].endswith("Z") for item in data)

    created = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "NEW_PROD", "name": "新险种"},
    )
    assert created.status_code == 201
    new_id = created.json()["data"]["id"]
    assert created.json()["data"]["status"] == "active"

    dup_code = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "NEW_PROD", "name": "另一个名称"},
    )
    assert dup_code.status_code == 409
    assert dup_code.json()["code"] == "DUPLICATE_RESOURCE"

    dup_name = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "OTHER_CODE", "name": "新险种"},
    )
    assert dup_name.status_code == 409

    bad_code = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "a", "name": "短编码"},
    )
    assert bad_code.status_code == 400
    assert any(e["field"] == "code" for e in bad_code.json()["errors"])

    renamed = await ctx.client.put(
        f"/api/v1/products/{new_id}",
        headers=ctx.headers,
        json={"code": "NEW_PROD", "name": "新险种改名"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["name"] == "新险种改名"

    dup_update = await ctx.client.put(
        f"/api/v1/products/{new_id}",
        headers=ctx.headers,
        json={"code": "NEW_PROD", "name": "定期寿险"},
    )
    assert dup_update.status_code == 409

    disabled = await ctx.client.patch(
        f"/api/v1/products/{new_id}/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    assert disabled.status_code == 200
    assert disabled.json()["data"]["status"] == "disabled"

    active_only = await ctx.client.get("/api/v1/products", headers=ctx.headers)
    assert all(item["code"] != "NEW_PROD" for item in active_only.json()["data"])
    all_products = await ctx.client.get(
        "/api/v1/products?include_disabled=true", headers=ctx.headers
    )
    assert any(item["code"] == "NEW_PROD" for item in all_products.json()["data"])

    missing = await ctx.client.put(
        "/api/v1/products/999999",
        headers=ctx.headers,
        json={"code": "NOPE", "name": "不存在"},
    )
    assert missing.status_code == 404
    bad_status = await ctx.client.patch(
        f"/api/v1/products/{new_id}/status",
        headers=ctx.headers,
        json={"status": "unknown"},
    )
    assert bad_status.status_code == 400
    assert any(e["field"] == "status" for e in bad_status.json()["errors"])
    missing_status = await ctx.client.patch(
        "/api/v1/products/999999/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    assert missing_status.status_code == 404

    staff_headers = await _create_user_with_role(
        ctx, username="bizstaff", role_code="business"
    )
    staff_list = await ctx.client.get("/api/v1/products", headers=staff_headers)
    assert staff_list.status_code == 200
    staff_all = await ctx.client.get(
        "/api/v1/products?include_disabled=true", headers=staff_headers
    )
    assert staff_all.status_code == 403
    assert staff_all.json()["code"] == "FORBIDDEN"
    no_auth = await ctx.client.get("/api/v1/products")
    assert no_auth.status_code == 401

    actions = [log.action for log in await _audit_actions(ctx)]
    assert {"product_create", "product_update", "product_status"} <= set(actions)


async def test_customer_search_api(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    ctx = await _seed_and_login_admin(client, sessionmaker, settings)
    products = await _products_by_code(ctx)
    registered = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-SEARCH-1", int(products["TERM_LIFE"]["id"])),
    )
    assert registered.status_code == 201

    by_name = await ctx.client.get(
        "/api/v1/customers/search?keyword=张", headers=ctx.headers
    )
    assert by_name.status_code == 200
    results = by_name.json()["data"]
    assert len(results) == 1
    assert results[0]["name"] == "张三"
    assert results[0]["id_type"] == "id_card"
    assert results[0]["id_number_masked"] == MASKED_ID_CARD
    assert results[0]["phone"] == "13800138000"
    assert HOLDER_ID_NUMBER not in by_name.text

    by_id = await ctx.client.get(
        "/api/v1/customers/search",
        params={"id_type": "id_card", "id_number": HOLDER_ID_NUMBER},
        headers=ctx.headers,
    )
    assert by_id.status_code == 200
    assert [c["name"] for c in by_id.json()["data"]] == ["张三"]

    no_params = await ctx.client.get("/api/v1/customers/search", headers=ctx.headers)
    assert no_params.status_code == 400
    assert no_params.json()["code"] == "VALIDATION_ERROR"

    no_type = await ctx.client.get(
        "/api/v1/customers/search",
        params={"id_number": HOLDER_ID_NUMBER},
        headers=ctx.headers,
    )
    assert no_type.status_code == 400
    assert any(e["field"] == "id_type" for e in no_type.json()["errors"])

    bad_id = await ctx.client.get(
        "/api/v1/customers/search",
        params={"id_type": "id_card", "id_number": "12345"},
        headers=ctx.headers,
    )
    assert bad_id.status_code == 400
    assert any(e["field"] == "id_number" for e in bad_id.json()["errors"])

    claims_headers = await _create_user_with_role(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await ctx.client.get(
        "/api/v1/customers/search?keyword=张", headers=claims_headers
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"


async def test_policy_register_lookup_detail_api(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    ctx = await _seed_and_login_admin(client, sessionmaker, settings)
    products = await _products_by_code(ctx)
    product_id = int(products["TERM_LIFE"]["id"])

    created = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-0001", product_id, remark="首单"),
    )
    assert created.status_code == 201
    policy = created.json()["data"]
    assert policy["policy_number"] == "P-0001"
    assert policy["product"] == {
        "id": product_id,
        "code": "TERM_LIFE",
        "name": "定期寿险",
        "status": "active",
    }
    assert policy["effective_date"] == "2026-01-01"
    assert policy["expiry_date"] == "2027-01-01"
    assert policy["remark"] == "首单"
    assert policy["policyholder"]["name"] == "张三"
    assert policy["policyholder"]["id_number_masked"] == MASKED_ID_CARD
    assert "id_number" not in policy["policyholder"]
    assert HOLDER_ID_NUMBER not in created.text
    assert policy["insured"]["name"] == "李四"
    assert policy["archives"] == []
    assert policy["created_at"].endswith("Z")
    policy_id = policy["id"]
    holder_id = policy["policyholder"]["id"]

    # 数据库中证件号加密存储且非明文
    async with ctx.sessionmaker() as session:
        customer = await session.get(CustomerModel, holder_id)
        assert customer is not None
        assert customer.id_number_encrypted != HOLDER_ID_NUMBER
        assert HOLDER_ID_NUMBER not in customer.id_number_encrypted
        assert customer.id_number_masked == MASKED_ID_CARD
        assert len(customer.id_number_hash) == 64

    # 第二份保单：投保人复用已有客户，被保险人内联新建
    second = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload(
            "P-0002",
            product_id,
            policyholder={"customer_id": holder_id},
            insured=_inline_customer(
                "王五", id_number="11010119900101123x", phone=None
            ),
        ),
    )
    assert second.status_code == 201
    second_data = second.json()["data"]
    assert second_data["policyholder"]["id"] == holder_id
    assert second_data["policyholder"]["name"] == "张三"
    assert second_data["insured"]["name"] == "王五"
    assert second_data["insured"]["id_number_masked"] == "110***********123X"
    assert second_data["insured"]["id"] != holder_id

    looked_up = await ctx.client.get(
        "/api/v1/policies/lookup",
        params={"policy_number": "P-0001"},
        headers=ctx.headers,
    )
    assert looked_up.status_code == 200
    assert looked_up.json()["data"]["id"] == policy_id
    assert looked_up.json()["data"]["policyholder"]["id"] == holder_id

    lookup_missing = await ctx.client.get(
        "/api/v1/policies/lookup",
        params={"policy_number": "P-NOPE"},
        headers=ctx.headers,
    )
    assert lookup_missing.status_code == 404
    assert lookup_missing.json()["code"] == "NOT_FOUND"

    detail = await ctx.client.get(f"/api/v1/policies/{policy_id}", headers=ctx.headers)
    assert detail.status_code == 200
    assert detail.json()["data"]["policy_number"] == "P-0001"
    missing_detail = await ctx.client.get("/api/v1/policies/999999", headers=ctx.headers)
    assert missing_detail.status_code == 404

    # 登记错误场景
    duplicate = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-0001", product_id),
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "POLICY_NUMBER_EXISTS"

    bad_dates = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload(
            "P-BAD-DATE",
            product_id,
            effective_date="2026-05-01",
            expiry_date="2026-04-30",
        ),
    )
    assert bad_dates.status_code == 400
    assert bad_dates.json()["errors"][0]["field"] == "expiry_date"

    missing_product = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-NO-PROD", 999999),
    )
    assert missing_product.status_code == 404

    missing_customer = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload(
            "P-NO-CUST", product_id, policyholder={"customer_id": 999999}
        ),
    )
    assert missing_customer.status_code == 404

    bad_id = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload(
            "P-BAD-ID",
            product_id,
            policyholder=_inline_customer("赵六", id_number="12345"),
        ),
    )
    assert bad_id.status_code == 400
    assert any(e["field"] == "id_number" for e in bad_id.json()["errors"])

    ambiguous_ref = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload(
            "P-AMBIG",
            product_id,
            policyholder={"customer_id": holder_id, "name": "冲突"},
        ),
    )
    assert ambiguous_ref.status_code == 400
    assert ambiguous_ref.json()["code"] == "VALIDATION_ERROR"

    empty_ref = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-EMPTY", product_id, policyholder={}),
    )
    assert empty_ref.status_code == 400

    # 停用险种不允许新登记
    medical_id = int(products["MEDICAL"]["id"])
    disable = await ctx.client.patch(
        f"/api/v1/products/{medical_id}/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    assert disable.status_code == 200
    inactive_product = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-INACTIVE", medical_id),
    )
    assert inactive_product.status_code == 400
    assert inactive_product.json()["errors"][0]["field"] == "product_id"

    # 无 archive:create 权限的角色不能登记
    claims_headers = await _create_user_with_role(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await ctx.client.post(
        "/api/v1/policies/register",
        headers=claims_headers,
        json=_register_payload("P-FORBIDDEN", product_id),
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    logs = await _audit_actions(ctx)
    register_logs = [log for log in logs if log.action == "policy_register"]
    assert len(register_logs) == 2
    assert register_logs[0].detail == {
        "policy_number": "P-0001",
        "product_id": product_id,
    }
    assert HOLDER_ID_NUMBER not in str([(log.detail, log.username) for log in logs])


async def test_policy_update_api(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    ctx = await _seed_and_login_admin(client, sessionmaker, settings)
    products = await _products_by_code(ctx)
    term_id = int(products["TERM_LIFE"]["id"])
    medical_id = int(products["MEDICAL"]["id"])

    created = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json=_register_payload("P-EDIT-1", term_id, remark="旧备注"),
    )
    assert created.status_code == 201
    policy_id = created.json()["data"]["id"]

    updated = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={
            "expiry_date": "2027-06-30",
            "remark": "新备注",
            "product_id": medical_id,
        },
    )
    assert updated.status_code == 200
    data = updated.json()["data"]
    assert data["expiry_date"] == "2027-06-30"
    assert data["remark"] == "新备注"
    assert data["product"]["id"] == medical_id

    loaded = await ctx.client.get(f"/api/v1/policies/{policy_id}", headers=ctx.headers)
    assert loaded.json()["data"]["remark"] == "新备注"
    assert loaded.json()["data"]["product"]["id"] == medical_id

    # 保持原险种不变（即使已停用）允许改其他字段
    await ctx.client.patch(
        f"/api/v1/products/{medical_id}/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    same_product = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"product_id": medical_id, "remark": None},
    )
    assert same_product.status_code == 200
    assert same_product.json()["data"]["remark"] is None
    assert same_product.json()["data"]["product"]["id"] == medical_id

    # 切换到已停用险种被拒
    other_disabled = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"product_id": term_id},
    )
    assert other_disabled.status_code == 200  # term 仍启用
    await ctx.client.patch(
        f"/api/v1/products/{term_id}/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    switch_to_disabled = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"product_id": term_id},
    )
    assert switch_to_disabled.status_code == 200  # 已是同一险种

    # 用另一启用险种验证拒绝停用险种：先切回 medical? medical 已停用；新建 active 险种后停用再切
    new_product = await ctx.client.post(
        "/api/v1/products",
        headers=ctx.headers,
        json={"code": "TEMP_PROD", "name": "临时险种"},
    )
    temp_id = new_product.json()["data"]["id"]
    await ctx.client.patch(
        f"/api/v1/products/{temp_id}/status",
        headers=ctx.headers,
        json={"status": "disabled"},
    )
    rejected = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"product_id": temp_id},
    )
    assert rejected.status_code == 400
    assert rejected.json()["errors"][0]["field"] == "product_id"

    bad_dates = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"effective_date": "2027-12-01"},
    )
    assert bad_dates.status_code == 400
    assert bad_dates.json()["errors"][0]["field"] == "expiry_date"

    missing_product = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"product_id": 999999},
    )
    assert missing_product.status_code == 404

    missing_policy = await ctx.client.patch(
        "/api/v1/policies/999999", headers=ctx.headers, json={"remark": "x"}
    )
    assert missing_policy.status_code == 404

    claims_headers = await _create_user_with_role(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=claims_headers,
        json={"remark": "越权"},
    )
    assert forbidden.status_code == 403

    # 存在已归档档案 → 保单锁定
    async with ctx.sessionmaker() as session:
        await SqlAlchemyArchiveRepository(session).create(
            policy_id=policy_id,
            contract_name="主合同",
            category=FileCategory.MAIN_CONTRACT,
            original_filename="main.pdf",
            file_ext="pdf",
            mime_type="application/pdf",
            file_size=100,
            sha256="a" * 64,
            object_key="contracts/test/lock-policy",
            status=ArchiveStatus.ARCHIVED,
            registered_by=ctx.admin_id,
            registered_at=utcnow(),
            remark=None,
        )
        await session.commit()
    locked = await ctx.client.patch(
        f"/api/v1/policies/{policy_id}",
        headers=ctx.headers,
        json={"remark": "锁定后修改"},
    )
    assert locked.status_code == 409
    assert locked.json()["code"] == "POLICY_LOCKED_BY_ARCHIVED"

    logs = await _audit_actions(ctx)
    update_logs = [log for log in logs if log.action == "policy_update"]
    assert update_logs
    assert update_logs[0].detail == {
        "changed": ["product_id", "expiry_date", "remark"]
    }


async def test_policy_ledger_list_filters_and_permissions(
    client: httpx.AsyncClient,
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    ctx = await _seed_and_login_admin(client, sessionmaker, settings)
    products = await _products_by_code(ctx)
    med_id = int(products["MEDICAL"]["id"])
    ci_id = int(products["CRITICAL_ILLNESS"]["id"])

    created_ids: list[int] = []
    for number, product_id in (
        ("MED_20260101000001", med_id),
        ("MEDX20260101000002", med_id),
        ("CI20260101000003", ci_id),
    ):
        resp = await ctx.client.post(
            "/api/v1/policies/register",
            headers=ctx.headers,
            json=_register_payload(number, product_id),
        )
        assert resp.status_code == 201, resp.text
        created_ids.append(int(resp.json()["data"]["id"]))

    # 为第一张保单写入一条已归档档案，验证档案数量统计
    async with sessionmaker() as session:
        now = utcnow()
        session.add(
            ArchiveModel(
                policy_id=created_ids[0],
                contract_name="医疗险保险合同",
                category=FileCategory.MAIN_CONTRACT.value,
                original_filename="医疗险保险合同.pdf",
                file_ext="pdf",
                mime_type="application/pdf",
                file_size=1024,
                sha256="a" * 64,
                object_key="contracts/2026/01/test-ledger-1",
                status=ArchiveStatus.ARCHIVED.value,
                registered_by=ctx.admin_id,
                registered_at=now,
                archived_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()

    listed = await ctx.client.get("/api/v1/policies", headers=ctx.headers)
    assert listed.status_code == 200
    data = listed.json()["data"]
    assert data["total"] == 3
    assert data["page"] == 1
    assert data["page_size"] == 20
    assert [item["policy_number"] for item in data["items"]] == [
        "CI20260101000003",
        "MEDX20260101000002",
        "MED_20260101000001",
    ]
    first = data["items"][0]
    assert first["product_name"] == "重疾险"
    assert first["policyholder_name"] == "张三"
    assert first["insured_name"] == "李四"
    assert first["archive_count"] == 0
    assert first["created_by_name"] == "系统管理员"
    med_item = data["items"][2]
    assert med_item["archive_count"] == 1
    assert med_item["archived_count"] == 1
    assert med_item["effective_date"] == "2026-01-01"

    by_keyword = await ctx.client.get(
        "/api/v1/policies?policy_number=MED_2026", headers=ctx.headers
    )
    assert by_keyword.json()["data"]["total"] == 1
    assert by_keyword.json()["data"]["items"][0]["policy_number"] == "MED_20260101000001"

    # LIKE 通配符按下划线字面量处理：MED_ 只命中 MED_2026...，不命中 MEDX...
    literal = await ctx.client.get(
        "/api/v1/policies?policy_number=MED_", headers=ctx.headers
    )
    assert [i["policy_number"] for i in literal.json()["data"]["items"]] == [
        "MED_20260101000001"
    ]

    by_product = await ctx.client.get(
        f"/api/v1/policies?product_id={ci_id}", headers=ctx.headers
    )
    assert by_product.json()["data"]["total"] == 1

    by_creator = await ctx.client.get(
        f"/api/v1/policies?created_by={ctx.admin_id}", headers=ctx.headers
    )
    assert by_creator.json()["data"]["total"] == 3
    none_creator = await ctx.client.get(
        "/api/v1/policies?created_by=999999", headers=ctx.headers
    )
    assert none_creator.json()["data"]["total"] == 0

    paged = await ctx.client.get(
        "/api/v1/policies?page=2&page_size=2", headers=ctx.headers
    )
    assert paged.json()["data"]["page"] == 2
    assert len(paged.json()["data"]["items"]) == 1
    assert paged.json()["data"]["total"] == 3

    bad_size = await ctx.client.get(
        "/api/v1/policies?page_size=101", headers=ctx.headers
    )
    assert bad_size.status_code == 400

    claims_headers = await _create_user_with_role(
        ctx, username="claims_ledger", role_code="claims"
    )
    claims_view = await ctx.client.get("/api/v1/policies", headers=claims_headers)
    assert claims_view.status_code == 200
    assert claims_view.json()["data"]["total"] == 3
    claims_create = await ctx.client.post(
        "/api/v1/policies/register",
        headers=claims_headers,
        json=_register_payload("CLAIMS_NOT_ALLOWED", med_id),
    )
    assert claims_create.status_code == 403

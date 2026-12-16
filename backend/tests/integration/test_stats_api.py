"""统计看板与明细导出接口集成测试（真实 MySQL 测试库）。"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
from urllib.parse import quote

import httpx
import pytest
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import ContractArchive as ContractArchiveModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.infrastructure.export.excel import COLUMNS, WORKSHEET_NAME, format_utc8
from app.seed import seed_all
from app.services import stats_service
from tests.fakes import FakeStorage

ADMIN_PASSWORD = "TestAdmin#2026"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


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
    biz_headers: dict[str, str]
    biz_user_id: int
    products: dict[str, int]
    ids: dict[str, int]
    times: dict[str, tuple[datetime, datetime | None]]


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


def _month_start(offset: int) -> datetime:
    now = utcnow()
    total = now.year * 12 + (now.month - 1) + offset
    year, month = divmod(total, 12)
    return datetime(year, month + 1, 1)


def _month_key(offset: int) -> str:
    start = _month_start(offset)
    return f"{start.year:04d}-{start.month:02d}"


def _month_time(offset: int, day: int = 5, hour: int = 10) -> datetime:
    return _month_start(offset).replace(day=day, hour=hour)


def _month_date(offset: int, day: int) -> str:
    return _month_start(offset).replace(day=day).strftime("%Y-%m-%d")


async def _role_ids(sessionmaker: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    async with sessionmaker() as session:
        rows = (await session.scalars(select(RoleModel))).all()
        return {row.code: row.id for row in rows}


async def _create_user_login(
    ctx: Ctx, *, username: str, role_code: str, password: str = "StaffPass123"
) -> tuple[int, dict[str, str]]:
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


async def _create_policy(
    ctx: Ctx,
    *,
    policy_number: str,
    product_id: int,
    holder_name: str,
    holder_id_number: str,
    holder_id_type: str = "id_card",
) -> int:
    created = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json={
            "policy_number": policy_number,
            "product_id": product_id,
            "effective_date": "2026-01-01",
            "expiry_date": "2027-01-01",
            "policyholder": {
                "name": holder_name,
                "id_type": holder_id_type,
                "id_number": holder_id_number,
                "phone": "13800138000",
            },
            "insured": {
                "name": holder_name,
                "id_type": holder_id_type,
                "id_number": holder_id_number,
            },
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
        files=[("files", (filename, PDF_BYTES, "application/pdf"))],
    )
    assert response.status_code == 201, response.text
    archive_id: int = response.json()["data"][0]["id"]
    return archive_id


async def _post_status(
    ctx: Ctx, headers: dict[str, str], archive_id: int, action: str, reason: str | None = None
) -> None:
    body: dict[str, object] = {"action": action}
    if reason is not None:
        body["reason"] = reason
    response = await ctx.client.post(
        f"/api/v1/archives/{archive_id}/status", headers=headers, json=body
    )
    assert response.status_code == 200, response.text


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
        "/api/v1/products?include_disabled=true", headers=ctx.headers
    )
    products = {item["code"]: int(item["id"]) for item in products_resp.json()["data"]}

    p1 = await _create_policy(
        ctx,
        policy_number="P-STAT-001",
        product_id=products["TERM_LIFE"],
        holder_name="张三",
        holder_id_number="360102199001011234",
    )
    p2 = await _create_policy(
        ctx,
        policy_number="P-STAT-002",
        product_id=products["MEDICAL"],
        holder_name="李四",
        holder_id_number="11010119900101123x",
    )
    p3 = await _create_policy(
        ctx,
        policy_number="P-STAT-003",
        product_id=products["ACCIDENT"],
        holder_name="王五",
        holder_id_number="91110000MA01234567",
        holder_id_type="credit_code",
    )

    ids: dict[str, int] = {}
    times: dict[str, tuple[datetime, datetime | None]] = {}

    ids["d1"] = await _upload_one(
        ctx,
        ctx.headers,
        p1,
        filename="d1.pdf",
        contract_name="归档合同一",
        category="main_contract",
    )
    await _post_status(ctx, ctx.headers, ids["d1"], "archive")
    times["d1"] = (_month_time(-1, 10, 10), _month_time(-1, 12, 9))

    ids["d2"] = await _upload_one(
        ctx,
        ctx.headers,
        p1,
        filename="d2.pdf",
        contract_name="归档合同二",
        category="main_contract",
    )
    await _post_status(ctx, ctx.headers, ids["d2"], "archive")
    times["d2"] = (_month_time(0, 5, 10), _month_time(0, 6, 9))

    ids["d3"] = await _upload_one(
        ctx,
        biz_headers,
        p2,
        filename="d3.pdf",
        contract_name="待归档合同",
        category="attachment",
    )
    times["d3"] = (_month_time(0, 5, 11), None)

    ids["d4"] = await _upload_one(
        ctx,
        biz_headers,
        p2,
        filename="d4.pdf",
        contract_name="待补正合同",
        category="endorsement",
    )
    await _post_status(ctx, biz_headers, ids["d4"], "return_correction", "资料不全")
    times["d4"] = (_month_time(0, 5, 12), None)

    ids["d5"] = await _upload_one(
        ctx,
        ctx.headers,
        p3,
        filename="d5.pdf",
        contract_name="作废合同",
        category="image",
    )
    await _post_status(ctx, ctx.headers, ids["d5"], "void", "作废处理")
    times["d5"] = (_month_time(-2, 10, 10), None)

    ids["d6"] = await _upload_one(
        ctx,
        biz_headers,
        p3,
        filename="d6.pdf",
        contract_name="=SUM(A1:A2)",
        category="main_contract",
    )
    await _post_status(ctx, biz_headers, ids["d6"], "archive")
    times["d6"] = (_month_time(0, 5, 13), _month_time(0, 6, 10))

    for key, (registered_at, archived_at) in times.items():
        await _set_times(ctx, ids[key], registered_at, archived_at)

    return Dataset(
        ctx=ctx,
        biz_headers=biz_headers,
        biz_user_id=biz_user_id,
        products=products,
        ids=ids,
        times=times,
    )


async def _dashboard(
    ctx: Ctx, headers: dict[str, str] | None = None, **params: object
) -> httpx.Response:
    return await ctx.client.get(
        "/api/v1/stats/dashboard",
        headers=headers or ctx.headers,
        params=params,
    )


async def _export(
    ctx: Ctx, headers: dict[str, str] | None = None, **params: object
) -> httpx.Response:
    return await ctx.client.get(
        "/api/v1/stats/archives/export",
        headers=headers or ctx.headers,
        params=params,
    )


async def test_dashboard_counts_trends_and_filters(ctx: Ctx) -> None:
    ds = await _build_dataset(ctx)
    products = ds.products

    default = await _dashboard(ctx, months=2)
    assert default.status_code == 200
    data = default.json()["data"]
    assert data["by_status"] == [
        {"status": "pending_archive", "label": "待归档", "count": 1},
        {"status": "pending_correction", "label": "待补正", "count": 1},
        {"status": "archived", "label": "已归档", "count": 3},
        {"status": "voided", "label": "已作废", "count": 1},
    ]
    assert data["by_product"] == [
        {"product_id": products["TERM_LIFE"], "product_name": "定期寿险", "count": 2},
        {"product_id": products["MEDICAL"], "product_name": "医疗险", "count": 2},
        {"product_id": products["ACCIDENT"], "product_name": "意外险", "count": 2},
    ]
    assert data["monthly"] == [
        {"month": _month_key(-1), "registered": 1, "archived": 1},
        {"month": _month_key(0), "registered": 4, "archived": 2},
    ]
    assert data["by_registrar"] == [
        {"user_id": ctx.admin_id, "real_name": "系统管理员", "count": 3},
        {"user_id": ds.biz_user_id, "real_name": "用户bizuser", "count": 3},
    ]

    three_months = await _dashboard(ctx, months=3)
    assert three_months.json()["data"]["monthly"] == [
        {"month": _month_key(-2), "registered": 1, "archived": 0},
        {"month": _month_key(-1), "registered": 1, "archived": 1},
        {"month": _month_key(0), "registered": 4, "archived": 2},
    ]

    medical = await _dashboard(ctx, months=2, product_id=products["MEDICAL"])
    medical_data = medical.json()["data"]
    assert [(s["status"], s["count"]) for s in medical_data["by_status"]] == [
        ("pending_archive", 1),
        ("pending_correction", 1),
        ("archived", 0),
        ("voided", 0),
    ]
    assert medical_data["by_product"] == [
        {"product_id": products["MEDICAL"], "product_name": "医疗险", "count": 2}
    ]
    assert medical_data["by_registrar"] == [
        {"user_id": ds.biz_user_id, "real_name": "用户bizuser", "count": 2}
    ]
    assert medical_data["monthly"] == [
        {"month": _month_key(-1), "registered": 0, "archived": 0},
        {"month": _month_key(0), "registered": 2, "archived": 0},
    ]

    # 当前月日期范围过滤（含边界）：仅 d2/d3/d4/d6
    date_filtered = await _dashboard(
        ctx,
        months=2,
        date_from=_month_date(0, 1),
        date_to=_month_date(0, 28),
    )
    date_data = date_filtered.json()["data"]
    assert [(s["status"], s["count"]) for s in date_data["by_status"]] == [
        ("pending_archive", 1),
        ("pending_correction", 1),
        ("archived", 2),
        ("voided", 0),
    ]
    assert date_data["by_product"] == [
        {"product_id": products["MEDICAL"], "product_name": "医疗险", "count": 2},
        {"product_id": products["TERM_LIFE"], "product_name": "定期寿险", "count": 1},
        {"product_id": products["ACCIDENT"], "product_name": "意外险", "count": 1},
    ]
    assert date_data["by_registrar"] == [
        {"user_id": ds.biz_user_id, "real_name": "用户bizuser", "count": 3},
        {"user_id": ctx.admin_id, "real_name": "系统管理员", "count": 1},
    ]
    assert date_data["monthly"] == [
        {"month": _month_key(-1), "registered": 0, "archived": 0},
        {"month": _month_key(0), "registered": 4, "archived": 2},
    ]

    bad_months = await _dashboard(ctx, months=0)
    assert bad_months.status_code == 400
    assert bad_months.json()["code"] == "VALIDATION_ERROR"
    assert bad_months.json()["errors"][0]["field"] == "months"
    bad_months_high = await _dashboard(ctx, months=37)
    assert bad_months_high.status_code == 400

    bad_date = await _dashboard(ctx, date_from="bad-date")
    assert bad_date.status_code == 400
    assert bad_date.json()["errors"][0]["field"] == "date_from"


async def test_stats_permissions(ctx: Ctx) -> None:
    await _build_dataset(ctx)

    no_auth = await ctx.client.get("/api/v1/stats/dashboard")
    assert no_auth.status_code == 401
    no_auth_export = await ctx.client.get("/api/v1/stats/archives/export")
    assert no_auth_export.status_code == 401

    _, claims_headers = await _create_user_login(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden_dashboard = await _dashboard(ctx, headers=claims_headers)
    assert forbidden_dashboard.status_code == 403
    assert forbidden_dashboard.json()["code"] == "FORBIDDEN"
    forbidden_export = await _export(ctx, headers=claims_headers)
    assert forbidden_export.status_code == 403

    _, biz_headers = await _create_user_login(
        ctx, username="statsbiz", role_code="business"
    )
    allowed_dashboard = await _dashboard(ctx, headers=biz_headers, months=2)
    assert allowed_dashboard.status_code == 200
    allowed_export = await _export(ctx, headers=biz_headers)
    assert allowed_export.status_code == 200


async def test_export_workbook_content_filters_and_audit(
    ctx: Ctx, monkeypatch: pytest.MonkeyPatch
) -> None:
    ds = await _build_dataset(ctx)

    response = await _export(ctx)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.headers["x-content-type-options"] == "nosniff"
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''" + quote("合同档案明细_", safe="") in disposition
    assert disposition.endswith(".xlsx")

    workbook = load_workbook(BytesIO(response.content))
    sheet = workbook[WORKSHEET_NAME]
    rows = list(sheet.iter_rows(values_only=True))
    assert rows[0] == COLUMNS
    assert len(rows) == 7  # 表头 + 6 条档案

    # 默认按登记时间倒序：d6(0月5日13时) 在最前
    d6_row = rows[1]
    registered_at, archived_at = ds.times["d6"]
    assert d6_row[0] == 1
    assert d6_row[1] == "P-STAT-003"
    assert d6_row[2] == "'=SUM(A1:A2)"  # Excel 公式注入防护前缀
    assert d6_row[3] == "主合同"
    assert d6_row[4] == "意外险"
    assert d6_row[5] == "王五"
    assert d6_row[6] == "911***********4567"
    assert d6_row[7] == "王五"
    assert d6_row[8] == "911***********4567"
    assert d6_row[9] == "d6.pdf"
    assert d6_row[10] == "pdf"
    assert d6_row[11] == round(len(PDF_BYTES) / 1024, 2)
    assert d6_row[12] == "已归档"
    assert d6_row[13] == "用户bizuser"
    assert d6_row[14] == format_utc8(registered_at)
    assert d6_row[15] == format_utc8(archived_at)
    assert d6_row[16] in ("", None)

    flattened = " ".join(
        str(cell) for row in rows[1:] for cell in row if cell is not None
    )
    assert "360102199001011234" not in flattened
    assert "11010119900101123X" not in flattened.upper()
    assert "91110000MA01234567" not in flattened

    # 按状态过滤导出：archived 3 条 → 表头 + 3 行（d6、d2、d1）
    archived_export = await _export(ctx, status="archived")
    assert archived_export.status_code == 200
    archived_rows = list(
        load_workbook(BytesIO(archived_export.content))[WORKSHEET_NAME].iter_rows(
            values_only=True
        )
    )
    assert len(archived_rows) == 4
    assert [row[0] for row in archived_rows[1:]] == [1, 2, 3]
    assert all(row[12] == "已归档" for row in archived_rows[1:])
    assert archived_rows[3][9] == "d1.pdf"
    assert archived_rows[3][15] == format_utc8(ds.times["d1"][1])

    # 按险种过滤导出：medical 2 条（d4、d3）
    medical_export = await _export(ctx, product_id=ds.products["MEDICAL"])
    assert medical_export.status_code == 200
    medical_rows = list(
        load_workbook(BytesIO(medical_export.content))[WORKSHEET_NAME].iter_rows(
            values_only=True
        )
    )
    assert len(medical_rows) == 3
    assert [row[9] for row in medical_rows[1:]] == ["d4.pdf", "d3.pdf"]
    assert medical_rows[1][12] == "待补正"
    assert medical_rows[2][12] == "待归档"

    # 超过上限（临时把上限调为 1）→ 422 EXPORT_TOO_LARGE，且不写审计
    async with ctx.sessionmaker() as session:
        before_audits = len(
            (await session.scalars(select(AuditLogModel))).all()
        )
    monkeypatch.setattr(stats_service, "MAX_EXPORT_ROWS", 1)
    too_large = await _export(ctx)
    assert too_large.status_code == 422
    assert too_large.json()["code"] == "EXPORT_TOO_LARGE"
    monkeypatch.undo()

    async with ctx.sessionmaker() as session:
        audit_rows = list(
            (
                await session.scalars(
                    select(AuditLogModel)
                    .where(AuditLogModel.action == "stats_export")
                    .order_by(AuditLogModel.id)
                )
            ).all()
        )
    assert len(audit_rows) == 3  # 三次成功导出
    assert audit_rows[0].detail["row_count"] == 6
    assert audit_rows[0].detail["filters"]["has_id_number_filter"] is False
    assert audit_rows[1].detail["row_count"] == 3
    assert audit_rows[1].detail["filters"]["statuses"] == ["archived"]
    assert audit_rows[2].detail["row_count"] == 2
    assert audit_rows[2].detail["filters"]["product_id"] == ds.products["MEDICAL"]
    serialized = str([(row.detail, row.username) for row in audit_rows])
    assert "360102199001011234" not in serialized
    assert "=SUM(A1:A2)" not in serialized
    async with ctx.sessionmaker() as session:
        after_audits = len((await session.scalars(select(AuditLogModel))).all())
    assert after_audits == before_audits  # 超限失败未写审计

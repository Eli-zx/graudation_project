"""档案详情/编辑/删除/状态流转接口集成测试（FakeStorage 注入，真实 MySQL 测试库）。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.models import ArchiveStatusLog as StatusLogModel
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import ContractArchive as ContractArchiveModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.seed import seed_all
from tests.fakes import FakeStorage

ADMIN_PASSWORD = "TestAdmin#2026"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
HOLDER_ID_FULL = "360102199001011234"


@dataclass
class Ctx:
    client: httpx.AsyncClient
    headers: dict[str, str]
    admin_id: int
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings
    storage: FakeStorage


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


async def _create_policy(ctx: Ctx, policy_number: str = "P-STATUS-0001") -> int:
    products = await ctx.client.get("/api/v1/products", headers=ctx.headers)
    product_id = next(
        item["id"] for item in products.json()["data"] if item["code"] == "TERM_LIFE"
    )
    created = await ctx.client.post(
        "/api/v1/policies/register",
        headers=ctx.headers,
        json={
            "policy_number": policy_number,
            "product_id": product_id,
            "effective_date": "2026-01-01",
            "expiry_date": "2027-01-01",
            "policyholder": {
                "name": "张三",
                "id_type": "id_card",
                "id_number": HOLDER_ID_FULL,
                "phone": "13800138000",
            },
            "insured": {
                "name": "李四",
                "id_type": "credit_code",
                "id_number": "91110000MA01234567",
            },
        },
    )
    assert created.status_code == 201, created.text
    policy_id: int = created.json()["data"]["id"]
    return policy_id


async def _upload_pdf(
    ctx: Ctx,
    policy_id: int,
    *,
    filename: str = "contract.pdf",
    contract_name: str = "主合同",
) -> dict[str, object]:
    metadata = json.dumps(
        [{"contract_name": contract_name, "category": "main_contract", "remark": "初始备注"}],
        ensure_ascii=False,
    )
    response = await ctx.client.post(
        f"/api/v1/policies/{policy_id}/archives",
        headers=ctx.headers,
        data={"metadata": metadata},
        files=[("files", (filename, PDF_BYTES, "application/pdf"))],
    )
    assert response.status_code == 201, response.text
    data: dict[str, object] = response.json()["data"][0]
    return data


async def _post_status(
    ctx: Ctx,
    archive_id: object,
    action: str,
    reason: str | None = None,
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    body: dict[str, object] = {"action": action}
    if reason is not None:
        body["reason"] = reason
    return await ctx.client.post(
        f"/api/v1/archives/{archive_id}/status",
        headers=headers or ctx.headers,
        json=body,
    )


async def _audit_logs(ctx: Ctx, action: str) -> list[AuditLogModel]:
    async with ctx.sessionmaker() as session:
        return list(
            (
                await session.scalars(
                    select(AuditLogModel)
                    .where(AuditLogModel.action == action)
                    .order_by(AuditLogModel.id)
                )
            ).all()
        )


async def test_archive_detail_and_update(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archive = await _upload_pdf(ctx, policy_id)
    archive_id = archive["id"]

    detail_resp = await ctx.client.get(
        f"/api/v1/archives/{archive_id}", headers=ctx.headers
    )
    assert detail_resp.status_code == 200
    detail = detail_resp.json()["data"]
    assert detail["contract_name"] == "主合同"
    assert detail["category"] == "main_contract"
    assert detail["original_filename"] == "contract.pdf"
    assert detail["file_ext"] == "pdf"
    assert detail["status"] == "pending_archive"
    assert detail["registered_by"] == ctx.admin_id
    assert detail["registered_by_name"] == "系统管理员"
    assert detail["registered_at"].endswith("Z")
    assert detail["archived_at"] is None
    assert detail["remark"] == "初始备注"
    assert detail["policy"] == {
        "id": policy_id,
        "policy_number": "P-STATUS-0001",
        "effective_date": "2026-01-01",
        "expiry_date": "2027-01-01",
        "remark": None,
    }
    assert detail["product"]["code"] == "TERM_LIFE"
    assert detail["policyholder"] == {
        "id": detail["policyholder"]["id"],
        "name": "张三",
        "id_type": "id_card",
        "id_number_masked": "360***********1234",
        "phone": "13800138000",
    }
    assert detail["insured"]["name"] == "李四"
    assert detail["insured"]["id_number_masked"] == "911***********4567"
    assert len(detail["status_logs"]) == 1
    first_log = detail["status_logs"][0]
    assert first_log["action"] == "register"
    assert first_log["from_status"] is None
    assert first_log["to_status"] == "pending_archive"
    assert first_log["reason"] is None
    assert first_log["operator_id"] == ctx.admin_id
    assert first_log["operator_name"] == "系统管理员"
    assert first_log["created_at"].endswith("Z")
    assert "object_key" not in detail_resp.text
    assert "preview_object_key" not in detail_resp.text
    assert HOLDER_ID_FULL not in detail_resp.text

    missing = await ctx.client.get("/api/v1/archives/999999", headers=ctx.headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "NOT_FOUND"

    claims_headers = await _create_staff_login(
        ctx, username="claimsuser", role_code="claims"
    )
    allowed = await ctx.client.get(
        f"/api/v1/archives/{archive_id}", headers=claims_headers
    )
    assert allowed.status_code == 200

    updated = await ctx.client.patch(
        f"/api/v1/archives/{archive_id}",
        headers=ctx.headers,
        json={"contract_name": " 改名合同 ", "category": "endorsement", "remark": "新备注"},
    )
    assert updated.status_code == 200
    updated_data = updated.json()["data"]
    assert updated_data["contract_name"] == "改名合同"
    assert updated_data["category"] == "endorsement"
    assert updated_data["remark"] == "新备注"

    cleared = await ctx.client.patch(
        f"/api/v1/archives/{archive_id}", headers=ctx.headers, json={"remark": None}
    )
    assert cleared.status_code == 200
    assert cleared.json()["data"]["remark"] is None

    reloaded = await ctx.client.get(
        f"/api/v1/archives/{archive_id}", headers=ctx.headers
    )
    assert reloaded.json()["data"]["remark"] is None
    assert reloaded.json()["data"]["contract_name"] == "改名合同"
    assert reloaded.json()["data"]["category"] == "endorsement"

    update_logs = await _audit_logs(ctx, "archive_update")
    assert len(update_logs) == 2
    assert update_logs[0].detail == {"changed": ["contract_name", "category", "remark"]}
    assert update_logs[1].detail == {"changed": ["remark"]}

    patch_missing = await ctx.client.patch(
        "/api/v1/archives/999999", headers=ctx.headers, json={"remark": "x"}
    )
    assert patch_missing.status_code == 404

    forbidden = await ctx.client.patch(
        f"/api/v1/archives/{archive_id}", headers=claims_headers, json={"remark": "越权"}
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    # 归档后禁止编辑
    archived = await _post_status(ctx, archive_id, "archive")
    assert archived.status_code == 200
    locked_edit = await ctx.client.patch(
        f"/api/v1/archives/{archive_id}", headers=ctx.headers, json={"remark": "已归档"}
    )
    assert locked_edit.status_code == 409
    assert locked_edit.json()["code"] == "ARCHIVE_NOT_EDITABLE"


async def test_status_transition_lifecycle_and_logs(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archive_id = (await _upload_pdf(ctx, policy_id))["id"]

    # 非法动作/缺少原因
    invalid_resubmit = await _post_status(ctx, archive_id, "resubmit")
    assert invalid_resubmit.status_code == 409
    assert invalid_resubmit.json()["code"] == "ARCHIVE_INVALID_TRANSITION"

    missing_reason = await _post_status(ctx, archive_id, "return_correction")
    assert missing_reason.status_code == 422
    assert missing_reason.json()["code"] == "REASON_REQUIRED"
    assert any(e["field"] == "reason" for e in missing_reason.json()["errors"])

    blank_reason = await _post_status(ctx, archive_id, "return_correction", "   ")
    assert blank_reason.status_code == 422
    assert blank_reason.json()["code"] == "REASON_REQUIRED"

    register_action = await _post_status(ctx, archive_id, "register")
    assert register_action.status_code == 400
    assert register_action.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "action" for e in register_action.json()["errors"])

    missing_archive = await _post_status(ctx, 999999, "archive")
    assert missing_archive.status_code == 404

    correction = await _post_status(
        ctx, archive_id, "return_correction", " 资料不全 "
    )
    assert correction.status_code == 200
    data = correction.json()["data"]
    assert data["status"] == "pending_correction"
    assert data["archived_at"] is None
    latest = data["status_logs"][0]
    assert latest["action"] == "return_correction"
    assert latest["from_status"] == "pending_archive"
    assert latest["to_status"] == "pending_correction"
    assert latest["reason"] == "资料不全"
    assert latest["operator_name"] == "系统管理员"

    resubmit = await _post_status(ctx, archive_id, "resubmit")
    assert resubmit.status_code == 200
    assert resubmit.json()["data"]["status"] == "pending_archive"
    assert resubmit.json()["data"]["status_logs"][0]["reason"] is None

    archived = await _post_status(ctx, archive_id, "archive")
    assert archived.status_code == 200
    archived_data = archived.json()["data"]
    assert archived_data["status"] == "archived"
    assert archived_data["archived_at"] is not None
    assert archived_data["archived_at"].endswith("Z")
    assert archived_data["status_logs"][0]["action"] == "archive"

    returned = await _post_status(ctx, archive_id, "return_to_pending", "退回重审")
    assert returned.status_code == 200
    returned_data = returned.json()["data"]
    assert returned_data["status"] == "pending_archive"
    assert returned_data["archived_at"] is None
    assert returned_data["status_logs"][0]["action"] == "return_to_pending"
    assert returned_data["status_logs"][0]["reason"] == "退回重审"

    assert (await _post_status(ctx, archive_id, "archive")).status_code == 200
    voided = await _post_status(ctx, archive_id, "void", "作废处理")
    assert voided.status_code == 200
    voided_data = voided.json()["data"]
    assert voided_data["status"] == "voided"
    assert voided_data["archived_at"] is None
    assert voided_data["status_logs"][0]["action"] == "void"
    assert voided_data["status_logs"][0]["from_status"] == "archived"
    assert voided_data["status_logs"][0]["to_status"] == "voided"

    terminal = await _post_status(ctx, archive_id, "void", "再次作废")
    assert terminal.status_code == 409
    assert terminal.json()["code"] == "ARCHIVE_INVALID_TRANSITION"

    edit_voided = await ctx.client.patch(
        f"/api/v1/archives/{archive_id}", headers=ctx.headers, json={"remark": "已作废"}
    )
    assert edit_voided.status_code == 409
    assert edit_voided.json()["code"] == "ARCHIVE_NOT_EDITABLE"

    audit_logs = await _audit_logs(ctx, "archive_status")
    assert len(audit_logs) == 6
    assert audit_logs[0].detail == {
        "from": "pending_archive",
        "to": "pending_correction",
        "action": "return_correction",
    }
    assert audit_logs[-1].detail == {
        "from": "archived",
        "to": "voided",
        "action": "void",
    }

    claims_headers = await _create_staff_login(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await _post_status(
        ctx, archive_id, "archive", headers=claims_headers
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"


async def test_delete_archive_rules_and_storage_cleanup(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    first = await _upload_pdf(ctx, policy_id, filename="first.pdf")
    first_id = first["id"]
    assert len(ctx.storage.objects) == 1

    deleted = await ctx.client.delete(
        f"/api/v1/archives/{first_id}", headers=ctx.headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["data"] == {"deleted": True, "storage_cleanup_failed": False}
    assert ctx.storage.objects == {}
    async with ctx.sessionmaker() as session:
        assert await session.get(ContractArchiveModel, first_id) is None
        remaining_logs = await session.scalar(
            select(func.count())
            .select_from(StatusLogModel)
            .where(StatusLogModel.archive_id == first_id)
        )
    assert remaining_logs == 0
    delete_logs = await _audit_logs(ctx, "archive_delete")
    assert len(delete_logs) == 1
    assert delete_logs[0].detail == {
        "archive_id": first_id,
        "original_filename": "first.pdf",
        "storage_cleanup_failed": False,
    }

    missing = await ctx.client.delete("/api/v1/archives/999999", headers=ctx.headers)
    assert missing.status_code == 404

    # 已归档不能删除
    second = await _upload_pdf(ctx, policy_id, filename="second.pdf")
    second_id = second["id"]
    assert (await _post_status(ctx, second_id, "archive")).status_code == 200
    rejected = await ctx.client.delete(
        f"/api/v1/archives/{second_id}", headers=ctx.headers
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "ARCHIVE_NOT_DELETABLE"
    assert len(ctx.storage.objects) == 1

    # 待补正可删除
    third = await _upload_pdf(ctx, policy_id, filename="third.pdf")
    third_id = third["id"]
    assert (
        await _post_status(ctx, third_id, "return_correction", "补正资料")
    ).status_code == 200
    third_deleted = await ctx.client.delete(
        f"/api/v1/archives/{third_id}", headers=ctx.headers
    )
    assert third_deleted.status_code == 200
    assert third_deleted.json()["data"]["deleted"] is True

    # 对象存储删除失败：DB 已删、返回清理失败标记、审计 detail 标记
    fourth = await _upload_pdf(ctx, policy_id, filename="fourth.pdf")
    fourth_id = fourth["id"]
    ctx.storage.fail_remove = True
    cleanup_failed = await ctx.client.delete(
        f"/api/v1/archives/{fourth_id}", headers=ctx.headers
    )
    assert cleanup_failed.status_code == 200
    assert cleanup_failed.json()["data"] == {
        "deleted": True,
        "storage_cleanup_failed": True,
    }
    async with ctx.sessionmaker() as session:
        assert await session.get(ContractArchiveModel, fourth_id) is None
    delete_logs = await _audit_logs(ctx, "archive_delete")
    assert delete_logs[-1].detail == {
        "archive_id": fourth_id,
        "original_filename": "fourth.pdf",
        "storage_cleanup_failed": True,
    }
    assert len(ctx.storage.objects) >= 1  # 删除失败的对象残留（模拟环境）
    ctx.storage.fail_remove = False

    claims_headers = await _create_staff_login(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await ctx.client.delete(
        f"/api/v1/archives/{second_id}", headers=claims_headers
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"


async def test_concurrent_status_change_only_one_succeeds(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archive_id = (await _upload_pdf(ctx, policy_id))["id"]

    first, second = await asyncio.gather(
        _post_status(ctx, archive_id, "archive"),
        _post_status(ctx, archive_id, "archive"),
    )

    assert sorted([first.status_code, second.status_code]) == [200, 409]
    conflict = first if first.status_code == 409 else second
    assert conflict.json()["code"] == "ARCHIVE_INVALID_TRANSITION"

    async with ctx.sessionmaker() as session:
        archive = await session.get(ContractArchiveModel, archive_id)
        assert archive is not None
        assert archive.status == "archived"
        logs = (
            await session.scalars(
                select(StatusLogModel)
                .where(StatusLogModel.archive_id == archive_id)
                .order_by(StatusLogModel.id)
            )
        ).all()
    assert [log.action for log in logs] == ["register", "archive"]
    status_audits = await _audit_logs(ctx, "archive_status")
    assert len(status_audits) == 1

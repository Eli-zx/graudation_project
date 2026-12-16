"""多文件上传接口集成测试（FakeStorage 注入，真实 MySQL 测试库）。"""

from __future__ import annotations

import hashlib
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
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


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


async def _create_policy(ctx: Ctx, policy_number: str = "P-UP-0001") -> int:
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
                "id_number": "360102199001011234",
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


def _metadata(items: list[dict[str, object]]) -> str:
    return json.dumps(items, ensure_ascii=False)


async def _upload(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    policy_id: int,
    metadata: str,
    files: list[tuple[str, bytes, str]],
) -> httpx.Response:
    multipart = [("files", (name, content, content_type)) for name, content, content_type in files]
    return await client.post(
        f"/api/v1/policies/{policy_id}/archives",
        headers=headers,
        data={"metadata": metadata},
        files=multipart,
    )


async def test_upload_success_creates_archives_logs_and_audit(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    metadata = _metadata(
        [
            {"contract_name": "主合同", "category": "main_contract", "remark": "首份"},
            {"contract_name": "附件", "category": "attachment"},
        ]
    )
    files = [
        ("contract.pdf", PDF_BYTES, "application/pdf"),
        ("scan.png", PNG_BYTES, "image/png"),
    ]

    response = await _upload(ctx.client, ctx.headers, policy_id, metadata, files)

    assert response.status_code == 201, response.text
    archives = response.json()["data"]
    assert len(archives) == 2
    first, second = archives
    assert first["policy_id"] == policy_id
    assert first["contract_name"] == "主合同"
    assert first["category"] == "main_contract"
    assert first["original_filename"] == "contract.pdf"
    assert first["file_ext"] == "pdf"
    assert first["mime_type"] == "application/pdf"
    assert first["file_size"] == len(PDF_BYTES)
    assert first["sha256"] == hashlib.sha256(PDF_BYTES).hexdigest()
    assert first["status"] == "pending_archive"
    assert first["registered_by"] == ctx.admin_id
    assert first["registered_at"].endswith("Z")
    assert first["archived_at"] is None
    assert first["remark"] == "首份"
    assert first["created_at"].endswith("Z")
    assert second["contract_name"] == "附件"
    assert second["category"] == "attachment"
    assert second["file_ext"] == "png"
    assert second["mime_type"] == "image/png"
    assert "object_key" not in response.text
    assert "preview_object_key" not in response.text

    assert len(ctx.storage.objects) == 2
    stored_contents = {data for data, _ in ctx.storage.objects.values()}
    assert stored_contents == {PDF_BYTES, PNG_BYTES}
    assert all(
        key.startswith("contracts/") for key in ctx.storage.objects
    )

    async with ctx.sessionmaker() as session:
        db_archives = (
            await session.scalars(select(ContractArchiveModel).order_by(ContractArchiveModel.id))
        ).all()
        assert len(db_archives) == 2
        assert all(row.status == "pending_archive" for row in db_archives)
        assert all(row.archived_at is None for row in db_archives)
        assert all(row.preview_object_key is None for row in db_archives)
        assert {row.object_key for row in db_archives} == set(ctx.storage.objects)

        status_logs = (
            await session.scalars(select(StatusLogModel).order_by(StatusLogModel.id))
        ).all()
        assert len(status_logs) == 2
        assert all(log.action == "register" for log in status_logs)
        assert all(log.from_status is None for log in status_logs)
        assert all(log.to_status == "pending_archive" for log in status_logs)
        assert all(log.operator_id == ctx.admin_id for log in status_logs)

        upload_logs = (
            await session.scalars(
                select(AuditLogModel)
                .where(AuditLogModel.action == "archive_upload")
                .order_by(AuditLogModel.id)
            )
        ).all()
        assert len(upload_logs) == 2
        assert upload_logs[0].detail == {
            "policy_id": policy_id,
            "archive_id": first["id"],
            "original_filename": "contract.pdf",
            "file_size": len(PDF_BYTES),
            "sha256_prefix": hashlib.sha256(PDF_BYTES).hexdigest()[:12],
        }

    detail = await ctx.client.get(f"/api/v1/policies/{policy_id}", headers=ctx.headers)
    assert detail.status_code == 200
    detail_archives = detail.json()["data"]["archives"]
    assert {item["contract_name"] for item in detail_archives} == {"主合同", "附件"}
    assert all(item["status"] == "pending_archive" for item in detail_archives)


async def test_upload_validation_and_permission_errors(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    one_meta = _metadata([{"contract_name": "主合同", "category": "main_contract"}])
    one_pdf = [("contract.pdf", PDF_BYTES, "application/pdf")]
    two_pdfs = one_pdf + [("second.pdf", PDF_BYTES, "application/pdf")]

    bad_json = await _upload(ctx.client, ctx.headers, policy_id, "not-json", one_pdf)
    assert bad_json.status_code == 400
    assert bad_json.json()["code"] == "VALIDATION_ERROR"
    assert any(e["field"] == "metadata" for e in bad_json.json()["errors"])

    missing_category = await _upload(
        ctx.client,
        ctx.headers,
        policy_id,
        _metadata([{"contract_name": "主合同"}]),
        one_pdf,
    )
    assert missing_category.status_code == 400
    assert any(e["field"] == "metadata" for e in missing_category.json()["errors"])

    mismatch = await _upload(ctx.client, ctx.headers, policy_id, one_meta, two_pdfs)
    assert mismatch.status_code == 400
    assert mismatch.json()["code"] == "VALIDATION_ERROR"

    empty_meta = await _upload(ctx.client, ctx.headers, policy_id, "[]", one_pdf)
    assert empty_meta.status_code == 400
    assert empty_meta.json()["code"] == "VALIDATION_ERROR"

    no_files = await ctx.client.post(
        f"/api/v1/policies/{policy_id}/archives",
        headers=ctx.headers,
        data={"metadata": one_meta},
    )
    assert no_files.status_code == 400
    assert no_files.json()["code"] == "VALIDATION_ERROR"

    eleven_meta = _metadata(
        [{"contract_name": f"文件{i}", "category": "attachment"} for i in range(11)]
    )
    eleven_files = [
        (f"file{i}.pdf", PDF_BYTES, "application/pdf") for i in range(11)
    ]
    too_many = await _upload(
        ctx.client, ctx.headers, policy_id, eleven_meta, eleven_files
    )
    assert too_many.status_code == 400
    assert too_many.json()["code"] == "VALIDATION_ERROR"

    forged = await _upload(
        ctx.client,
        ctx.headers,
        policy_id,
        one_meta,
        [("fake.pdf", PNG_BYTES, "application/pdf")],
    )
    assert forged.status_code == 422
    assert forged.json()["code"] == "FILE_CONTENT_MISMATCH"

    disallowed = await _upload(
        ctx.client,
        ctx.headers,
        policy_id,
        one_meta,
        [("evil.exe", b"MZ", "application/octet-stream")],
    )
    assert disallowed.status_code == 422
    assert disallowed.json()["code"] == "FILE_TYPE_NOT_ALLOWED"

    oversize_bytes = b"%PDF-1.4\n" + b"0" * (20 * 1024 * 1024 + 10)
    oversize = await _upload(
        ctx.client,
        ctx.headers,
        policy_id,
        one_meta,
        [("huge.pdf", oversize_bytes, "application/pdf")],
    )
    assert oversize.status_code == 413
    assert oversize.json()["code"] == "FILE_TOO_LARGE"

    missing_policy = await _upload(ctx.client, ctx.headers, 999999, one_meta, one_pdf)
    assert missing_policy.status_code == 404
    assert missing_policy.json()["code"] == "NOT_FOUND"

    claims_headers = await _create_staff_login(
        ctx, username="claimsuser", role_code="claims"
    )
    forbidden = await _upload(ctx.client, claims_headers, policy_id, one_meta, one_pdf)
    assert forbidden.status_code == 403
    assert forbidden.json()["code"] == "FORBIDDEN"

    assert ctx.storage.upload_calls == []
    assert ctx.storage.objects == {}
    async with ctx.sessionmaker() as session:
        count = await session.scalar(
            select(func.count()).select_from(ContractArchiveModel)
        )
    assert count == 0


async def test_upload_storage_failure_compensates_and_returns_500(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    metadata = _metadata(
        [
            {"contract_name": "文件一", "category": "main_contract"},
            {"contract_name": "文件二", "category": "attachment"},
        ]
    )
    files = [
        ("a.pdf", PDF_BYTES, "application/pdf"),
        ("b.png", PNG_BYTES, "image/png"),
    ]
    ctx.storage.fail_upload_on_call = 2

    failed = await _upload(ctx.client, ctx.headers, policy_id, metadata, files)

    assert failed.status_code == 500
    assert failed.json()["code"] == "INTERNAL_ERROR"
    assert "模拟上传失败" not in failed.text
    assert ctx.storage.objects == {}
    assert ctx.storage.removed_keys == [ctx.storage.upload_calls[0]]

    async with ctx.sessionmaker() as session:
        archives_count = await session.scalar(
            select(func.count()).select_from(ContractArchiveModel)
        )
        logs_count = await session.scalar(select(func.count()).select_from(StatusLogModel))
        upload_audits = await session.scalar(
            select(func.count())
            .select_from(AuditLogModel)
            .where(AuditLogModel.action == "archive_upload")
        )
    assert archives_count == 0
    assert logs_count == 0
    assert upload_audits == 0

    # 故障恢复后可正常上传（无脏状态残留）
    retry = await _upload(
        ctx.client,
        ctx.headers,
        policy_id,
        _metadata([{"contract_name": "重试文件", "category": "main_contract"}]),
        [("retry.pdf", PDF_BYTES, "application/pdf")],
    )
    assert retry.status_code == 201
    assert len(ctx.storage.objects) == 1
    assert retry.json()["data"][0]["contract_name"] == "重试文件"

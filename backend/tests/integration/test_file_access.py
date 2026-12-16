"""预览/下载接口集成测试（FakeStorage + FakeOfdConverter 注入，真实 MySQL 测试库）。"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import ContractArchive as ContractArchiveModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.seed import seed_all
from tests.fakes import FakeStorage

ADMIN_PASSWORD = "TestAdmin#2026"
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
RESULT_PDF = b"%PDF-1.4\nconverted by fake\n%%EOF\n"
SAMPLE_OFD = (Path(__file__).resolve().parents[1] / "fixtures" / "sample.ofd").read_bytes()


class FakeOfdConverter:
    def __init__(self, result: bytes = RESULT_PDF, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    async def to_pdf(self, src_path: Path) -> bytes:
        self.calls += 1
        assert src_path.exists()
        if self.error is not None:
            raise self.error
        return self.result


@dataclass
class Ctx:
    client: httpx.AsyncClient
    headers: dict[str, str]
    admin_id: int
    sessionmaker: async_sessionmaker[AsyncSession]
    settings: Settings
    storage: FakeStorage
    converter: FakeOfdConverter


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
    from app.api.v1.deps import get_ofd_converter, get_storage
    from app.main import create_app

    storage = FakeStorage()
    converter = FakeOfdConverter()
    app = create_app()
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[get_ofd_converter] = lambda: converter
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
            converter=converter,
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


async def _create_policy(ctx: Ctx, policy_number: str = "P-FILE-0001") -> int:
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


async def _upload_files(
    ctx: Ctx,
    policy_id: int,
    items: list[tuple[str, bytes, str, str, str]],
) -> list[dict[str, object]]:
    metadata = json.dumps(
        [
            {"contract_name": contract_name, "category": category}
            for _, _, _, contract_name, category in items
        ],
        ensure_ascii=False,
    )
    files = [(name, content, ctype) for name, content, ctype, _, _ in items]
    response = await ctx.client.post(
        f"/api/v1/policies/{policy_id}/archives",
        headers=ctx.headers,
        data={"metadata": metadata},
        files=[("files", item) for item in files],
    )
    assert response.status_code == 201, response.text
    data: list[dict[str, object]] = response.json()["data"]
    return data


async def _preview_logs(ctx: Ctx) -> list[AuditLogModel]:
    async with ctx.sessionmaker() as session:
        return list(
            (
                await session.scalars(
                    select(AuditLogModel)
                    .where(AuditLogModel.action.in_(["file_preview", "file_download"]))
                    .order_by(AuditLogModel.id)
                )
            ).all()
        )


async def test_pdf_and_image_preview_and_download(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archives = await _upload_files(
        ctx,
        policy_id,
        [
            ("contract.pdf", PDF_BYTES, "application/pdf", "主合同", "main_contract"),
            ("scan.png", PNG_BYTES, "image/png", "扫描件", "image"),
        ],
    )
    pdf_id = archives[0]["id"]
    png_id = archives[1]["id"]

    pdf_preview = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/preview", headers=ctx.headers
    )
    assert pdf_preview.status_code == 200
    assert pdf_preview.content == PDF_BYTES
    assert pdf_preview.headers["content-type"].startswith("application/pdf")
    assert pdf_preview.headers["content-disposition"].startswith("inline;")
    assert "filename*=UTF-8''contract.pdf" in pdf_preview.headers["content-disposition"]
    assert pdf_preview.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in pdf_preview.headers["cache-control"]
    assert pdf_preview.headers["x-request-id"]

    png_preview = await ctx.client.get(
        f"/api/v1/archives/{png_id}/preview", headers=ctx.headers
    )
    assert png_preview.status_code == 200
    assert png_preview.content == PNG_BYTES
    assert png_preview.headers["content-type"].startswith("image/png")

    pdf_download = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/download", headers=ctx.headers
    )
    assert pdf_download.status_code == 200
    assert pdf_download.content == PDF_BYTES
    assert pdf_download.headers["content-disposition"].startswith("attachment;")
    assert 'filename="download.pdf"' in pdf_download.headers["content-disposition"]
    assert "filename*=UTF-8''contract.pdf" in pdf_download.headers["content-disposition"]
    assert pdf_download.headers["x-content-type-options"] == "nosniff"

    png_download = await ctx.client.get(
        f"/api/v1/archives/{png_id}/download", headers=ctx.headers
    )
    assert png_download.status_code == 200
    assert png_download.content == PNG_BYTES
    assert png_download.headers["content-disposition"].startswith("attachment;")
    assert 'filename="download.png"' in png_download.headers["content-disposition"]

    assert ctx.converter.calls == 0

    logs = await _preview_logs(ctx)
    previews = [log for log in logs if log.action == "file_preview"]
    downloads = [log for log in logs if log.action == "file_download"]
    assert len(previews) == 2
    assert all(log.result == "success" for log in previews)
    assert previews[0].resource_id == str(pdf_id)
    assert previews[0].detail == {
        "archive_id": pdf_id,
        "format": "pdf",
        "converted": False,
    }
    assert previews[1].detail == {
        "archive_id": png_id,
        "format": "png",
        "converted": False,
    }
    assert len(downloads) == 2
    assert downloads[0].detail == {"archive_id": pdf_id, "format": "pdf"}
    assert downloads[1].detail == {"archive_id": png_id, "format": "png"}


async def test_ofd_preview_converts_once_then_uses_cache(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archives = await _upload_files(
        ctx,
        policy_id,
        [("electronic.ofd", SAMPLE_OFD, "application/ofd", "电子合同", "main_contract")],
    )
    archive_id = archives[0]["id"]
    preview_key = f"previews/{hashlib.sha256(SAMPLE_OFD).hexdigest()}.pdf"

    first = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert first.status_code == 200
    assert first.headers["content-type"].startswith("application/pdf")
    assert first.content == RESULT_PDF
    assert ctx.converter.calls == 1
    assert preview_key in ctx.storage.objects
    assert ctx.storage.objects[preview_key][0] == RESULT_PDF

    async with ctx.sessionmaker() as session:
        row = await session.get(ContractArchiveModel, archive_id)
        assert row is not None
        assert row.preview_object_key == preview_key

    second = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert second.status_code == 200
    assert second.content == RESULT_PDF
    assert ctx.converter.calls == 1  # 命中缓存，不再调用转换器

    logs = [
        log for log in await _preview_logs(ctx) if log.action == "file_preview"
    ]
    assert len(logs) == 2
    assert logs[0].detail == {
        "archive_id": archive_id,
        "format": "ofd",
        "converted": True,
    }
    assert logs[1].detail == {
        "archive_id": archive_id,
        "format": "ofd",
        "converted": False,
    }

    # 缓存对象丢失时重新转换
    del ctx.storage.objects[preview_key]
    third = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert third.status_code == 200
    assert third.content == RESULT_PDF
    assert ctx.converter.calls == 2
    assert preview_key in ctx.storage.objects


async def test_ofd_preview_failures_degrade_and_download_still_works(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archives = await _upload_files(
        ctx,
        policy_id,
        [("electronic.ofd", SAMPLE_OFD, "application/ofd", "电子合同", "main_contract")],
    )
    archive_id = archives[0]["id"]

    ctx.converter.error = RuntimeError("conversion exploded")
    failed = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert failed.status_code == 422
    assert failed.json()["code"] == "OFD_PREVIEW_FAILED"
    assert failed.json()["message"] == "OFD 预览转换失败，请下载原文件查看"
    assert "conversion exploded" not in failed.text

    ctx.converter.error = None
    ctx.converter.result = b"not-a-pdf-bytes"
    invalid = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "OFD_PREVIEW_FAILED"

    assert not any(key.startswith("previews/") for key in ctx.storage.objects)
    async with ctx.sessionmaker() as session:
        row = await session.get(ContractArchiveModel, archive_id)
        assert row is not None
        assert row.preview_object_key is None

    failures = [
        log
        for log in await _preview_logs(ctx)
        if log.action == "file_preview" and log.result == "failure"
    ]
    assert len(failures) == 2
    assert failures[0].detail == {
        "archive_id": archive_id,
        "format": "ofd",
        "converted": False,
    }

    # 降级下载原 OFD 文件可用
    download = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/download", headers=ctx.headers
    )
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("application/ofd")
    assert download.content == SAMPLE_OFD
    assert 'filename="download.ofd"' in download.headers["content-disposition"]
    calls_before = ctx.converter.calls

    # 转换恢复正常后可预览并写缓存
    ctx.converter.result = RESULT_PDF
    recovered = await ctx.client.get(
        f"/api/v1/archives/{archive_id}/preview", headers=ctx.headers
    )
    assert recovered.status_code == 200
    assert recovered.content == RESULT_PDF
    assert ctx.converter.calls == calls_before + 1


async def test_preview_and_download_auth_permissions_and_not_found(ctx: Ctx) -> None:
    policy_id = await _create_policy(ctx)
    archives = await _upload_files(
        ctx,
        policy_id,
        [("contract.pdf", PDF_BYTES, "application/pdf", "主合同", "main_contract")],
    )
    pdf_id = archives[0]["id"]

    no_auth_preview = await ctx.client.get(f"/api/v1/archives/{pdf_id}/preview")
    assert no_auth_preview.status_code == 401
    assert no_auth_preview.json()["code"] == "AUTH_REQUIRED"
    no_auth_download = await ctx.client.get(f"/api/v1/archives/{pdf_id}/download")
    assert no_auth_download.status_code == 401

    claims_headers = await _create_staff_login(
        ctx, username="claimsuser", role_code="claims"
    )
    allowed_preview = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/preview", headers=claims_headers
    )
    assert allowed_preview.status_code == 200
    assert allowed_preview.content == PDF_BYTES
    allowed_download = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/download", headers=claims_headers
    )
    assert allowed_download.status_code == 200

    # 收回理赔角色的 file:preview / file:download 权限 → 同一 token 下一请求立即 403
    roles = await _role_ids(ctx.sessionmaker)
    revoked = await ctx.client.put(
        f"/api/v1/roles/{roles['claims']}/permissions",
        headers=ctx.headers,
        json={"permission_ids": []},
    )
    assert revoked.status_code == 200
    forbidden_preview = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/preview", headers=claims_headers
    )
    assert forbidden_preview.status_code == 403
    assert forbidden_preview.json()["code"] == "FORBIDDEN"
    forbidden_download = await ctx.client.get(
        f"/api/v1/archives/{pdf_id}/download", headers=claims_headers
    )
    assert forbidden_download.status_code == 403

    missing_preview = await ctx.client.get(
        "/api/v1/archives/999999/preview", headers=ctx.headers
    )
    assert missing_preview.status_code == 404
    assert missing_preview.json()["code"] == "NOT_FOUND"
    missing_download = await ctx.client.get(
        "/api/v1/archives/999999/download", headers=ctx.headers
    )
    assert missing_download.status_code == 404

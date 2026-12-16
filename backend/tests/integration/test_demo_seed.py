"""演示数据种子集成测试（真实测试库 + FakeStorage，小样本）。"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import FernetCipher, IdNumberHasher, verify_password
from app.demo_seed import DemoSeedOptions, demo_seed, format_report
from app.domain.demo_generator import (
    DEMO_USERS,
    DemoSourceData,
    generate_demo_dataset,
)
from app.domain.enums import AuditAction, RoleCode, UserStatus
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.infrastructure.db.models import ArchiveStatusLog as ArchiveStatusLogModel
from app.infrastructure.db.models import AuditLog as AuditLogModel
from app.infrastructure.db.models import ContractArchive as ContractArchiveModel
from app.infrastructure.db.models import Customer as CustomerModel
from app.infrastructure.db.models import InsuranceProduct as ProductModel
from app.infrastructure.db.models import Policy as PolicyModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import User as UserModel
from app.infrastructure.db.models import UserRole as UserRoleModel
from app.seed import seed_all
from tests.fakes import FakeStorage

_DATA_DIR = Path(__file__).resolve().parents[2] / "app" / "demo_data"
_NOW = datetime(2026, 12, 17, 4, 0, tzinfo=UTC)


def _load_sources() -> DemoSourceData:
    return DemoSourceData(
        person_names=tuple(
            (_DATA_DIR / "person_names.txt").read_text(encoding="utf-8").split()
        ),
        company_names=tuple(
            (_DATA_DIR / "company_names.txt").read_text(encoding="utf-8").split()
        ),
        area_codes=tuple((_DATA_DIR / "area_codes.txt").read_text(encoding="utf-8").split()),
    )


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def sessionmaker(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)


@pytest.fixture(scope="module")
def sources() -> DemoSourceData:
    return _load_sources()


async def _count(sessionmaker: async_sessionmaker[AsyncSession], model: object) -> int:
    async with sessionmaker() as session:
        return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_demo_seed_writes_consistent_dataset(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    options = DemoSeedOptions(archives=60, seed=42)

    report = await demo_seed(
        sessionmaker, storage, settings, options=options, now=_NOW, sources=sources
    )
    expected = generate_demo_dataset(
        60,
        seed=42,
        now=_NOW,
        sources=sources,
        admin_username=settings.admin_username,
    )

    assert report.users_created == len(DEMO_USERS)
    assert report.users_reused == 0
    assert report.products_created == 5
    assert report.products_existing == 5
    assert report.archives_created == 60
    assert report.customers_created == len(expected.customers)
    assert report.policies_created == len(expected.policies)
    assert report.objects_uploaded == 60
    assert sum(report.archive_status_counts.values()) == 60
    assert report.status_logs_created == sum(len(a.status_logs) for a in expected.archives)
    assert report.audits_created == len(expected.audits)
    assert report.reset_performed is False
    assert report.elapsed_seconds >= 0
    text = format_report(report)
    assert "档案: 60" in text and "[demo] 演示数据生成完成" in text

    assert await _count(sessionmaker, UserModel) == len(DEMO_USERS) + 1
    assert await _count(sessionmaker, ProductModel) == 10
    assert await _count(sessionmaker, CustomerModel) == len(expected.customers)
    assert await _count(sessionmaker, PolicyModel) == len(expected.policies)
    assert await _count(sessionmaker, ContractArchiveModel) == 60
    assert await _count(sessionmaker, ArchiveStatusLogModel) == report.status_logs_created
    assert await _count(sessionmaker, AuditLogModel) == len(expected.audits)
    assert await _count(sessionmaker, UserRoleModel) == len(DEMO_USERS) + 1

    async with sessionmaker() as session:
        users = {
            row.username: row for row in (await session.scalars(select(UserModel))).all()
        }
        assert {users[name].status for name in ("zhenghao", "machao", "wangfang")} == {
            UserStatus.PENDING.value,
            UserStatus.DISABLED.value,
            UserStatus.ACTIVE.value,
        }
        assert all(row.must_change_password for name, row in users.items() if name != "admin")

        customer_rows = (
            await session.scalars(select(CustomerModel).order_by(CustomerModel.id))
        ).all()
        cipher = FernetCipher(settings.fernet_key)
        hasher = IdNumberHasher(settings.id_hash_secret)
        for row, expected_customer in zip(customer_rows, expected.customers, strict=True):
            assert row.name == expected_customer.name
            assert row.id_type == expected_customer.id_type.value
            assert cipher.decrypt(row.id_number_encrypted) == expected_customer.id_number
            assert row.id_number_hash == hasher.hash(expected_customer.id_number)
            assert row.id_number_masked == expected_customer.id_number_masked
            assert row.phone == expected_customer.phone

        archive_rows = (
            await session.scalars(
                select(ContractArchiveModel).order_by(ContractArchiveModel.id)
            )
        ).all()
        for row, expected_archive in zip(archive_rows, expected.archives, strict=True):
            assert row.contract_name == expected_archive.contract_name
            assert row.category == expected_archive.category.value
            assert row.file_ext == expected_archive.file_ext
            assert row.mime_type == expected_archive.mime_type
            assert row.status == expected_archive.status.value
            assert row.registered_at == expected_archive.registered_at
            assert row.archived_at == expected_archive.archived_at
            assert row.preview_object_key is None
            assert row.object_key.startswith("contracts/")
            stored_bytes, content_type = storage.objects[row.object_key]
            assert content_type == expected_archive.mime_type
            assert len(stored_bytes) == row.file_size
            assert hashlib.sha256(stored_bytes).hexdigest() == row.sha256

        audit_rows = (
            await session.scalars(select(AuditLogModel).order_by(AuditLogModel.id))
        ).all()
        assert len(audit_rows) == len(expected.audits)
        for row, expected_audit in zip(audit_rows, expected.audits, strict=True):
            assert row.action == expected_audit.action.value
            assert row.result == expected_audit.result.value
            assert row.username == expected_audit.username
            assert row.created_at == expected_audit.created_at
            assert re.fullmatch(r"[0-9a-f]{32}", row.request_id or "")
        update_rows = [
            row for row in audit_rows if row.action == AuditAction.ARCHIVE_UPDATE.value
        ]
        assert update_rows
        for row in update_rows:
            assert row.resource_id is not None
            assert row.detail == {"changed": ["remark"]}
        failure_rows = [
            row for row in audit_rows if row.action == AuditAction.LOGIN_FAILURE.value
        ]
        assert failure_rows
        assert all(row.resource_id is not None for row in failure_rows)
        policy_rows = [
            row for row in audit_rows if row.action == AuditAction.POLICY_REGISTER.value
        ]
        assert len(policy_rows) == len(expected.policies)
        assert all(row.resource_id is not None for row in policy_rows)
        upload_rows = [row for row in audit_rows if row.action == AuditAction.ARCHIVE_UPLOAD.value]
        assert len(upload_rows) == 60
        for row in upload_rows:
            assert row.detail is not None
            archive_id = int(row.resource_id or "")
            assert row.detail["archive_id"] == archive_id
            archive_row = next(a for a in archive_rows if a.id == archive_id)
            assert row.detail["policy_id"] == archive_row.policy_id
            assert row.detail["original_filename"] == archive_row.original_filename
            assert row.detail["file_size"] == archive_row.file_size
            assert row.detail["sha256_prefix"] == archive_row.sha256[:12]
        status_log_rows = [
            row for row in (await session.scalars(select(ArchiveStatusLogModel))).all()
        ]
        assert {row.action for row in status_log_rows} >= {"register", "archive"}

    assert len(storage.objects) == 60
    assert all(key.startswith("contracts/") for key in storage.objects)


async def test_demo_seed_rejects_same_seed_twice(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    options = DemoSeedOptions(archives=30, seed=7)
    await demo_seed(sessionmaker, storage, settings, options=options, now=_NOW, sources=sources)
    upload_calls = len(storage.upload_calls)
    archive_count = await _count(sessionmaker, ContractArchiveModel)

    with pytest.raises(DomainError) as exc_info:
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=48, seed=7),
            now=datetime(2027, 1, 5, 4, 0, tzinfo=UTC),
            sources=sources,
        )

    assert exc_info.value.code == ErrorCode.DUPLICATE_RESOURCE
    assert len(storage.upload_calls) == upload_calls
    assert await _count(sessionmaker, ContractArchiveModel) == archive_count


async def test_demo_seed_reset_cleans_business_data_and_objects(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    await demo_seed(
        sessionmaker,
        storage,
        settings,
        options=DemoSeedOptions(archives=30, seed=11),
        now=_NOW,
        sources=sources,
    )
    old_keys = set(storage.objects)
    async with sessionmaker() as session:
        old_policy_numbers = set((await session.scalars(select(PolicyModel.policy_number))).all())

    report = await demo_seed(
        sessionmaker,
        storage,
        settings,
        options=DemoSeedOptions(archives=40, seed=12, reset=True),
        now=_NOW,
        sources=sources,
    )

    assert report.reset_performed is True
    assert report.reset_rows_deleted["contract_archives"] == 30
    assert report.reset_rows_deleted["customers"] > 0
    assert report.reset_objects_removed >= 30
    assert report.archives_created == 40
    assert report.users_created == 0
    assert report.users_reused == len(DEMO_USERS)
    assert report.products_created == 0
    assert report.products_existing == 10
    assert old_keys <= set(storage.removed_keys)
    assert len(storage.objects) == 40
    assert set(storage.objects).isdisjoint(old_keys)
    assert await _count(sessionmaker, ContractArchiveModel) == 40
    async with sessionmaker() as session:
        current_policy_numbers = set(
            (await session.scalars(select(PolicyModel.policy_number))).all()
        )
    assert current_policy_numbers.isdisjoint(old_policy_numbers)


async def test_reset_is_forbidden_in_production(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    await demo_seed(
        sessionmaker,
        storage,
        settings,
        options=DemoSeedOptions(archives=24, seed=3),
        now=_NOW,
        sources=sources,
    )
    archive_count = await _count(sessionmaker, ContractArchiveModel)
    prod_settings = settings.model_copy(update={"environment": "production"})

    with pytest.raises(DomainError) as exc_info:
        await demo_seed(
            sessionmaker,
            storage,
            prod_settings,
            options=DemoSeedOptions(archives=24, seed=3, reset=True),
            now=_NOW,
            sources=sources,
        )

    assert exc_info.value.code == ErrorCode.FORBIDDEN
    assert await _count(sessionmaker, ContractArchiveModel) == archive_count


async def test_demo_seed_requires_seed_prerequisites(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    storage = FakeStorage()

    with pytest.raises(DomainError) as exc_info:
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=12, seed=1),
            now=_NOW,
            sources=sources,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert storage.upload_calls == []
    assert await _count(sessionmaker, ContractArchiveModel) == 0
    assert await _count(sessionmaker, CustomerModel) == 0


async def test_demo_user_password_from_env(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_USER_PASSWORD", "DemoPass#2026")
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()

    await demo_seed(
        sessionmaker,
        storage,
        settings,
        options=DemoSeedOptions(archives=24, seed=5),
        now=_NOW,
        sources=sources,
    )

    async with sessionmaker() as session:
        user = (
            await session.scalars(select(UserModel).where(UserModel.username == "wangfang"))
        ).one()
        assert await verify_password("DemoPass#2026", user.password_hash)
        assert user.must_change_password is True
        role_codes = (
            await session.scalars(
                select(RoleModel.code)
                .join(UserRoleModel, UserRoleModel.role_id == RoleModel.id)
                .where(UserRoleModel.user_id == user.id)
            )
        ).all()
        assert role_codes == [RoleCode.BUSINESS.value]


async def test_upload_failure_compensates_uploaded_objects(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    storage.fail_upload_on_call = 2

    with pytest.raises(InfrastructureError):
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=12, seed=9),
            now=_NOW,
            sources=sources,
        )

    assert storage.objects == {}
    assert storage.removed_keys
    for model in (
        CustomerModel,
        PolicyModel,
        ContractArchiveModel,
        ArchiveStatusLogModel,
        AuditLogModel,
    ):
        assert await _count(sessionmaker, model) == 0


async def test_database_failure_compensates_uploaded_objects(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()

    async def _boom(*args: object, **kwargs: object) -> tuple[int, int]:
        raise RuntimeError("模拟数据库写入失败")

    monkeypatch.setattr("app.demo_seed._write_dataset", _boom)

    with pytest.raises(RuntimeError, match="模拟数据库写入失败"):
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=12, seed=9),
            now=_NOW,
            sources=sources,
        )

    assert storage.objects == {}
    assert len(storage.removed_keys) == 12
    assert await _count(sessionmaker, ContractArchiveModel) == 0


def test_demo_users_use_all_three_user_statuses() -> None:
    statuses = {user.status for user in DEMO_USERS}
    assert statuses == {UserStatus.ACTIVE, UserStatus.PENDING, UserStatus.DISABLED}
    role_codes = {code for user in DEMO_USERS for code in user.role_codes}
    assert role_codes == {RoleCode.BUSINESS, RoleCode.CLAIMS, RoleCode.SERVICE}


async def test_reset_checks_prerequisites_before_destroying_data(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await seed_all(sessionmaker, settings)
    storage = FakeStorage()
    await demo_seed(
        sessionmaker,
        storage,
        settings,
        options=DemoSeedOptions(archives=24, seed=4),
        now=_NOW,
        sources=sources,
    )
    archive_count = await _count(sessionmaker, ContractArchiveModel)
    objects_before = set(storage.objects)
    removed_before = list(storage.removed_keys)
    monkeypatch.setenv("DEMO_USER_PASSWORD", "short")

    with pytest.raises(DomainError) as exc_info:
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=24, seed=4, reset=True),
            now=_NOW,
            sources=sources,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert await _count(sessionmaker, ContractArchiveModel) == archive_count
    assert set(storage.objects) == objects_before
    assert storage.removed_keys == removed_before


async def test_reset_without_seed_prerequisites_is_not_destructive(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    sources: DemoSourceData,
) -> None:
    storage = FakeStorage()

    with pytest.raises(DomainError) as exc_info:
        await demo_seed(
            sessionmaker,
            storage,
            settings,
            options=DemoSeedOptions(archives=12, seed=1, reset=True),
            now=_NOW,
            sources=sources,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert storage.removed_keys == []
    assert await _count(sessionmaker, ContractArchiveModel) == 0

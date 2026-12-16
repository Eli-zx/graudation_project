"""种子脚本集成测试：首次写入、幂等重跑、不覆盖非管理员角色配置、管理员保护。"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.domain.enums import PermissionCode, RoleCode, UserStatus
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.models import InsuranceProduct as InsuranceProductModel
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import RolePermission, UserRole
from app.infrastructure.db.models import User as UserModel
from app.seed import SEED_PERMISSIONS, SEED_PRODUCTS, seed_all

ALL_PERMISSION_CODES = {seed.code for seed in SEED_PERMISSIONS}
BUSINESS_CODES = {
    PermissionCode.ARCHIVE_VIEW.value,
    PermissionCode.ARCHIVE_CREATE.value,
    PermissionCode.ARCHIVE_UPDATE.value,
    PermissionCode.ARCHIVE_STATUS.value,
    PermissionCode.ARCHIVE_DELETE.value,
    PermissionCode.FILE_PREVIEW.value,
    PermissionCode.FILE_DOWNLOAD.value,
    PermissionCode.STATS_VIEW.value,
    PermissionCode.STATS_EXPORT.value,
}
READONLY_CODES = {
    PermissionCode.ARCHIVE_VIEW.value,
    PermissionCode.FILE_PREVIEW.value,
    PermissionCode.FILE_DOWNLOAD.value,
}
ADMIN_PASSWORD = "TestAdmin#2026"


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.fixture
def sessionmaker(db_engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)


async def _role_permission_codes(session: AsyncSession, role_code: str) -> set[str]:
    rows = (
        await session.scalars(
            select(PermissionModel.code)
            .join(RolePermission, RolePermission.permission_id == PermissionModel.id)
            .join(RoleModel, RoleModel.id == RolePermission.role_id)
            .where(RoleModel.code == role_code)
        )
    ).all()
    return set(rows)


async def _count(session: AsyncSession, model: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_first_run_creates_all_seed_data(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report = await seed_all(sessionmaker, settings)

    assert report.permissions_created == 13
    assert report.permissions_updated == 0
    assert report.roles_created == 4
    assert report.roles_skipped == 0
    assert report.role_permissions_created == 9 + 3 + 3
    assert report.admin_permissions_added == 13
    assert report.admin_permissions_removed == 0
    assert report.admin_created is True
    assert report.products_created == 5
    assert report.products_skipped is False

    permissions = (await session.scalars(select(PermissionModel))).all()
    assert {p.code for p in permissions} == ALL_PERMISSION_CODES
    assert len(permissions) == 13

    roles = (await session.scalars(select(RoleModel))).all()
    assert {r.code for r in roles} == {"business", "claims", "service", "admin"}
    assert all(r.is_builtin for r in roles)

    assert await _role_permission_codes(session, RoleCode.BUSINESS.value) == BUSINESS_CODES
    assert await _role_permission_codes(session, RoleCode.CLAIMS.value) == READONLY_CODES
    assert await _role_permission_codes(session, RoleCode.SERVICE.value) == READONLY_CODES
    assert await _role_permission_codes(session, RoleCode.ADMIN.value) == ALL_PERMISSION_CODES

    admin = (
        await session.execute(select(UserModel).where(UserModel.username == "admin"))
    ).scalar_one()
    assert admin.status == UserStatus.ACTIVE.value
    assert admin.must_change_password is True
    assert admin.password_hash != ADMIN_PASSWORD
    assert admin.password_hash.startswith("$2b$12$")
    assert await verify_password(ADMIN_PASSWORD, admin.password_hash) is True
    admin_role_ids = (
        await session.scalars(
            select(RoleModel.code)
            .join(UserRole, UserRole.role_id == RoleModel.id)
            .where(UserRole.user_id == admin.id)
        )
    ).all()
    assert list(admin_role_ids) == ["admin"]

    products = (await session.scalars(select(InsuranceProductModel))).all()
    assert len(products) == 5
    assert {(p.code, p.name) for p in products} == set(SEED_PRODUCTS)
    assert all(p.status == "active" for p in products)

    output = capsys.readouterr().out
    assert "[seed]" in output
    assert ADMIN_PASSWORD not in output
    assert admin.password_hash not in output


async def test_second_run_is_idempotent(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
) -> None:
    await seed_all(sessionmaker, settings)
    counts_before = {
        "permissions": await _count(session, PermissionModel),
        "roles": await _count(session, RoleModel),
        "role_permissions": await _count(session, RolePermission),
        "users": await _count(session, UserModel),
        "user_roles": await _count(session, UserRole),
        "products": await _count(session, InsuranceProductModel),
    }

    report = await seed_all(sessionmaker, settings)

    assert report.permissions_created == 0
    assert report.permissions_updated == 0
    assert report.roles_created == 0
    assert report.roles_skipped == 4
    assert report.role_permissions_created == 0
    assert report.admin_permissions_added == 0
    assert report.admin_permissions_removed == 0
    assert report.admin_created is False
    assert report.products_created == 0
    assert report.products_skipped is True

    counts_after = {
        "permissions": await _count(session, PermissionModel),
        "roles": await _count(session, RoleModel),
        "role_permissions": await _count(session, RolePermission),
        "users": await _count(session, UserModel),
        "user_roles": await _count(session, UserRole),
        "products": await _count(session, InsuranceProductModel),
    }
    assert counts_after == counts_before


async def test_rerun_keeps_non_admin_customizations_and_syncs_admin(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
) -> None:
    await seed_all(sessionmaker, settings)

    # 1) 管理员在界面上把业务人员角色改为只保留 archive:view
    business_role = (
        await session.execute(select(RoleModel).where(RoleModel.code == "business"))
    ).scalar_one()
    archive_view_id = (
        await session.execute(
            select(PermissionModel.id).where(PermissionModel.code == "archive:view")
        )
    ).scalar_one()
    await session.execute(
        delete(RolePermission).where(RolePermission.role_id == business_role.id)
    )
    session.add(RolePermission(role_id=business_role.id, permission_id=archive_view_id))
    # 2) 权限点名称被改名、加入一个自定义权限点
    status_perm = (
        await session.execute(
            select(PermissionModel).where(PermissionModel.code == "archive:status")
        )
    ).scalar_one()
    status_perm.name = "被改名"
    custom_perm = PermissionModel(
        code="custom:extra", name="自定义权限", module="归档业务", type="action", sort_order=99
    )
    session.add(custom_perm)
    # 3) 险种被停用
    product = (
        await session.execute(select(InsuranceProductModel).order_by(InsuranceProductModel.id))
    ).scalars().first()
    assert product is not None
    product.status = "disabled"
    # 4) 管理员已完成首次改密
    admin = (
        await session.execute(select(UserModel).where(UserModel.username == "admin"))
    ).scalar_one()
    admin.must_change_password = False
    await session.commit()

    report = await seed_all(sessionmaker, settings)

    # 非管理员角色权限不被覆盖
    assert await _role_permission_codes(session, RoleCode.BUSINESS.value) == {
        "archive:view"
    }
    assert report.role_permissions_created == 0
    # 权限点名称同步回种子值；自定义权限点保留；管理员同步包含自定义权限点
    await session.refresh(status_perm)
    assert status_perm.name == "状态维护"
    assert report.permissions_updated == 1
    assert report.permissions_created == 0
    assert await _role_permission_codes(session, RoleCode.ADMIN.value) == (
        ALL_PERMISSION_CODES | {"custom:extra"}
    )
    assert report.admin_permissions_added == 1
    # 险种已有数据时不覆盖
    await session.refresh(product)
    assert product.status == "disabled"
    assert report.products_skipped is True
    # 已有管理员不被重置
    await session.refresh(admin)
    assert admin.must_change_password is False
    assert report.admin_created is False


async def test_admin_sync_removes_missing_and_restores_removed_permissions(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
) -> None:
    await seed_all(sessionmaker, settings)
    admin_role = (
        await session.execute(select(RoleModel).where(RoleModel.code == "admin"))
    ).scalar_one()
    first_perm_id = (
        await session.execute(select(PermissionModel.id).order_by(PermissionModel.id))
    ).scalars().first()
    assert first_perm_id is not None
    await session.execute(
        delete(RolePermission).where(
            RolePermission.role_id == admin_role.id,
            RolePermission.permission_id == first_perm_id,
        )
    )
    await session.commit()

    report = await seed_all(sessionmaker, settings)

    assert report.admin_permissions_added == 1
    assert report.admin_permissions_removed == 0
    assert await _role_permission_codes(session, RoleCode.ADMIN.value) == ALL_PERMISSION_CODES


async def test_admin_not_created_when_other_users_exist(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
) -> None:
    session.add(
        UserModel(
            username="regular",
            password_hash=await hash_password("RegularPass1"),
            real_name="普通用户",
            phone=None,
            status=UserStatus.ACTIVE.value,
            must_change_password=False,
        )
    )
    await session.commit()

    report = await seed_all(sessionmaker, settings)

    assert report.admin_created is False
    admin_count = int(
        await session.scalar(
            select(func.count()).select_from(UserModel).where(UserModel.username == "admin")
        )
        or 0
    )
    assert admin_count == 0
    # 权限点与角色仍正常初始化
    assert await _count(session, PermissionModel) == 13
    assert await _count(session, RoleModel) == 4


async def test_admin_not_created_when_username_already_exists_even_without_admin_role(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    settings: Settings,
) -> None:
    session.add(
        UserModel(
            username="admin",
            password_hash=await hash_password("AnotherPass1"),
            real_name="已存在同名用户",
            phone=None,
            status=UserStatus.ACTIVE.value,
            must_change_password=False,
        )
    )
    await session.commit()

    report = await seed_all(sessionmaker, settings)

    assert report.admin_created is False
    users = (await session.scalars(select(UserModel))).all()
    assert len(users) == 1
    assert await verify_password("AnotherPass1", users[0].password_hash) is True


async def test_weak_admin_password_rejected_and_transaction_rolled_back(
    sessionmaker: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ADMIN_PASSWORD", "12345678")
    weak_settings = Settings(_env_file=None)  # type: ignore[call-arg]

    with pytest.raises(DomainError) as exc_info:
        await seed_all(sessionmaker, weak_settings)

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "password"
    # 事务整体回滚，不留下半初始化数据
    assert await _count(session, PermissionModel) == 0
    assert await _count(session, RoleModel) == 0
    assert await _count(session, UserModel) == 0
    assert await _count(session, InsuranceProductModel) == 0

"""种子脚本：初始化权限点、预置角色与权限、默认管理员、示例险种（幂等）。

运行：cd backend && uv run python -m app.seed

幂等规则（Spec 7.9）：
- 权限点按 code 插入缺失项，已存在则同步名称/分组/类型/排序，不删除多余项；
- 角色按 code 插入缺失项（is_builtin=True）；
- admin 角色每次同步为全部权限点；其余预置角色仅在其新建时写入预置权限点，
  已存在角色不覆盖管理员在界面上做的调整；
- 默认管理员仅当「系统中没有任何用户且该用户名不存在」时创建，首次登录强制改密；
- 示例险种仅在险种表为空时写入；
- 输出只打印数量摘要，不打印任何密码/密钥。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.security import hash_password
from app.domain.enums import (
    PermissionCode,
    ProductStatus,
    RoleCode,
    UserStatus,
)
from app.domain.errors import DomainError
from app.domain.identity import validate_password_policy
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import (
    InsuranceProduct as InsuranceProductModel,
)
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.models import RolePermission, UserRole
from app.infrastructure.db.models import User as UserModel


@dataclass(frozen=True)
class PermissionSeed:
    code: str
    name: str
    module: str
    type: str
    sort_order: int


@dataclass(frozen=True)
class RoleSeed:
    code: str
    name: str
    description: str
    permission_codes: tuple[str, ...]


@dataclass(frozen=True)
class SeedReport:
    permissions_created: int
    permissions_updated: int
    roles_created: int
    roles_skipped: int
    role_permissions_created: int
    admin_permissions_added: int
    admin_permissions_removed: int
    admin_created: bool
    products_created: int
    products_skipped: bool


SEED_PERMISSIONS: tuple[PermissionSeed, ...] = (
    PermissionSeed(PermissionCode.ARCHIVE_VIEW.value, "合同档案查询", "归档业务", "menu", 1),
    PermissionSeed(PermissionCode.ARCHIVE_CREATE.value, "业务登记与上传", "归档业务", "menu", 2),
    PermissionSeed(
        PermissionCode.ARCHIVE_UPDATE.value, "编辑档案/保单信息", "归档业务", "action", 3
    ),
    PermissionSeed(PermissionCode.ARCHIVE_STATUS.value, "状态维护", "归档业务", "action", 4),
    PermissionSeed(PermissionCode.ARCHIVE_DELETE.value, "删除合同档案", "归档业务", "action", 5),
    PermissionSeed(PermissionCode.FILE_PREVIEW.value, "在线预览", "归档业务", "action", 6),
    PermissionSeed(PermissionCode.FILE_DOWNLOAD.value, "文件下载", "归档业务", "action", 7),
    PermissionSeed(PermissionCode.STATS_VIEW.value, "统计看板", "统计", "menu", 1),
    PermissionSeed(PermissionCode.STATS_EXPORT.value, "导出统计明细", "统计", "action", 2),
    PermissionSeed(PermissionCode.USER_MANAGE.value, "用户管理", "系统管理", "menu", 1),
    PermissionSeed(PermissionCode.ROLE_MANAGE.value, "角色权限设置", "系统管理", "menu", 2),
    PermissionSeed(PermissionCode.PRODUCT_MANAGE.value, "险种字典管理", "系统管理", "menu", 3),
    PermissionSeed(PermissionCode.AUDIT_VIEW.value, "审计日志查询", "系统管理", "menu", 4),
)

_BUSINESS_PERMISSIONS: tuple[str, ...] = (
    PermissionCode.ARCHIVE_VIEW.value,
    PermissionCode.ARCHIVE_CREATE.value,
    PermissionCode.ARCHIVE_UPDATE.value,
    PermissionCode.ARCHIVE_STATUS.value,
    PermissionCode.ARCHIVE_DELETE.value,
    PermissionCode.FILE_PREVIEW.value,
    PermissionCode.FILE_DOWNLOAD.value,
    PermissionCode.STATS_VIEW.value,
    PermissionCode.STATS_EXPORT.value,
)

_READONLY_PERMISSIONS: tuple[str, ...] = (
    PermissionCode.ARCHIVE_VIEW.value,
    PermissionCode.FILE_PREVIEW.value,
    PermissionCode.FILE_DOWNLOAD.value,
)

SEED_ROLES: tuple[RoleSeed, ...] = (
    RoleSeed(
        RoleCode.BUSINESS.value,
        "业务人员",
        "负责合同登记、文件上传与归档状态维护",
        _BUSINESS_PERMISSIONS,
    ),
    RoleSeed(
        RoleCode.CLAIMS.value,
        "理赔人员",
        "合同档案检索、在线预览与下载",
        _READONLY_PERMISSIONS,
    ),
    RoleSeed(
        RoleCode.SERVICE.value,
        "客服人员",
        "合同档案检索、在线预览与下载",
        _READONLY_PERMISSIONS,
    ),
    RoleSeed(
        RoleCode.ADMIN.value,
        "管理员",
        "系统管理，固定拥有全部权限",
        (),
    ),
)

SEED_PRODUCTS: tuple[tuple[str, str], ...] = (
    ("TERM_LIFE", "定期寿险"),
    ("CRITICAL_ILLNESS", "重疾险"),
    ("MEDICAL", "医疗险"),
    ("ACCIDENT", "意外险"),
    ("PROPERTY", "企业财产险"),
)


async def _seed_permissions(session: AsyncSession) -> tuple[int, int]:
    existing = {
        row.code: row for row in (await session.scalars(select(PermissionModel))).all()
    }
    created = 0
    updated = 0
    for seed in SEED_PERMISSIONS:
        row = existing.get(seed.code)
        if row is None:
            session.add(
                PermissionModel(
                    code=seed.code,
                    name=seed.name,
                    module=seed.module,
                    type=seed.type,
                    sort_order=seed.sort_order,
                )
            )
            created += 1
            continue
        if (row.name, row.module, row.type, row.sort_order) != (
            seed.name,
            seed.module,
            seed.type,
            seed.sort_order,
        ):
            row.name = seed.name
            row.module = seed.module
            row.type = seed.type
            row.sort_order = seed.sort_order
            row.updated_at = utcnow()
            updated += 1
    await session.flush()
    return created, updated


async def _seed_roles(session: AsyncSession) -> tuple[dict[str, RoleModel], set[str], int]:
    existing = {row.code: row for row in (await session.scalars(select(RoleModel))).all()}
    role_rows: dict[str, RoleModel] = {}
    created_codes: set[str] = set()
    skipped = 0
    for seed in SEED_ROLES:
        row = existing.get(seed.code)
        if row is None:
            row = RoleModel(
                code=seed.code,
                name=seed.name,
                description=seed.description,
                is_builtin=True,
            )
            session.add(row)
            created_codes.add(seed.code)
        else:
            skipped += 1
        role_rows[seed.code] = row
    await session.flush()
    return role_rows, created_codes, skipped


async def _seed_role_permissions(
    session: AsyncSession,
    role_rows: dict[str, RoleModel],
    created_codes: set[str],
) -> tuple[int, int, int]:
    permissions = (await session.scalars(select(PermissionModel))).all()
    perm_by_code = {row.code: row for row in permissions}

    preset_created = 0
    # 非管理员角色：仅新建时写入预置权限点
    for seed in SEED_ROLES:
        if seed.code == RoleCode.ADMIN.value or seed.code not in created_codes:
            continue
        role_row = role_rows[seed.code]
        for perm_code in seed.permission_codes:
            session.add(
                RolePermission(role_id=role_row.id, permission_id=perm_by_code[perm_code].id)
            )
            preset_created += 1
    await session.flush()

    # 管理员角色：每次同步为全部权限点（含额外自定义权限点）
    admin_role = role_rows[RoleCode.ADMIN.value]
    all_ids = {row.id for row in permissions}
    current_ids = set(
        (
            await session.scalars(
                select(RolePermission.permission_id).where(
                    RolePermission.role_id == admin_role.id
                )
            )
        ).all()
    )
    to_add = sorted(all_ids - current_ids)
    to_remove = sorted(current_ids - all_ids)
    if to_remove:
        await session.execute(
            delete(RolePermission).where(
                RolePermission.role_id == admin_role.id,
                RolePermission.permission_id.in_(to_remove),
            )
        )
    for permission_id in to_add:
        session.add(RolePermission(role_id=admin_role.id, permission_id=permission_id))
    await session.flush()
    return preset_created, len(to_add), len(to_remove)


async def _seed_default_admin(
    session: AsyncSession,
    settings: Settings,
    admin_role: RoleModel,
) -> bool:
    existing = (
        await session.execute(
            select(UserModel).where(UserModel.username == settings.admin_username)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False
    user_count = int(await session.scalar(select(func.count()).select_from(UserModel)) or 0)
    if user_count > 0:
        return False

    validate_password_policy(settings.admin_password)
    admin_user = UserModel(
        username=settings.admin_username,
        password_hash=await hash_password(settings.admin_password),
        real_name="系统管理员",
        phone=None,
        status=UserStatus.ACTIVE.value,
        must_change_password=True,
    )
    session.add(admin_user)
    await session.flush()
    session.add(UserRole(user_id=admin_user.id, role_id=admin_role.id))
    await session.flush()
    return True


async def _seed_products(session: AsyncSession) -> tuple[int, bool]:
    count = int(
        await session.scalar(select(func.count()).select_from(InsuranceProductModel)) or 0
    )
    if count > 0:
        return 0, True
    for code, name in SEED_PRODUCTS:
        session.add(
            InsuranceProductModel(code=code, name=name, status=ProductStatus.ACTIVE.value)
        )
    await session.flush()
    return len(SEED_PRODUCTS), False


def _print_report(report: SeedReport) -> None:
    print(
        f"[seed] 权限点: 新增 {report.permissions_created}，同步更新 {report.permissions_updated}"
    )
    print(
        f"[seed] 角色: 新增 {report.roles_created}，跳过已存在 {report.roles_skipped}"
    )
    print(
        f"[seed] 角色权限: 预置新增 {report.role_permissions_created}；"
        f"管理员同步新增 {report.admin_permissions_added}、移除 {report.admin_permissions_removed}"
    )
    print(
        f"[seed] 默认管理员: {'已创建（首次登录需修改密码）' if report.admin_created else '跳过'}"
    )
    product_summary = (
        "跳过"
        if report.products_skipped
        else f"已写入 {report.products_created} 条"
    )
    print(f"[seed] 示例险种: {product_summary}")


async def seed_all(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> SeedReport:
    async with session_factory() as session:
        try:
            perms_created, perms_updated = await _seed_permissions(session)
            role_rows, created_role_codes, roles_skipped = await _seed_roles(session)
            preset_created, admin_added, admin_removed = await _seed_role_permissions(
                session, role_rows, created_role_codes
            )
            admin_created = await _seed_default_admin(
                session, settings, role_rows[RoleCode.ADMIN.value]
            )
            products_created, products_skipped = await _seed_products(session)
            await session.commit()
        except DomainError:
            await session.rollback()
            raise
        except Exception:
            await session.rollback()
            raise

    report = SeedReport(
        permissions_created=perms_created,
        permissions_updated=perms_updated,
        roles_created=len(created_role_codes),
        roles_skipped=roles_skipped,
        role_permissions_created=preset_created,
        admin_permissions_added=admin_added,
        admin_permissions_removed=admin_removed,
        admin_created=admin_created,
        products_created=products_created,
        products_skipped=products_skipped,
    )
    _print_report(report)
    return report


async def _main() -> None:
    from app.core.config import get_settings
    from app.infrastructure.db.session import dispose_engine, get_sessionmaker

    settings = get_settings()
    await seed_all(get_sessionmaker(), settings)
    await dispose_engine()


if __name__ == "__main__":
    asyncio.run(_main())

"""用户 / 角色 / 权限仓储集成测试（真实 MySQL 测试库）。"""

from __future__ import annotations

from dataclasses import replace

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import User
from app.domain.enums import RoleCode, UserStatus
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.models import Permission as PermissionModel
from app.infrastructure.db.models import Role as RoleModel
from app.infrastructure.db.repositories.role_repo import (
    SqlAlchemyPermissionRepository,
    SqlAlchemyRoleRepository,
)
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository


async def _add_permission(
    session: AsyncSession,
    code: str,
    name: str,
    module: str = "归档业务",
    type_: str = "menu",
    sort_order: int = 0,
) -> PermissionModel:
    row = PermissionModel(
        code=code, name=name, module=module, type=type_, sort_order=sort_order
    )
    session.add(row)
    await session.flush()
    return row


async def _add_role(session: AsyncSession, code: str, name: str) -> RoleModel:
    row = RoleModel(code=code, name=name, description=None, is_builtin=True)
    session.add(row)
    await session.flush()
    return row


async def _create_user(
    session: AsyncSession,
    username: str = "alice",
    status: UserStatus = UserStatus.ACTIVE,
    real_name: str | None = None,
) -> User:
    repo = SqlAlchemyUserRepository(session)
    return await repo.create(
        username=username,
        password_hash="bcrypt-hash",
        real_name=real_name or username.title(),
        phone=None,
        status=status,
        must_change_password=False,
    )


async def test_user_create_get_update_and_username_exists(session: AsyncSession) -> None:
    repo = SqlAlchemyUserRepository(session)

    user = await repo.create(
        username="alice",
        password_hash="hash-1",
        real_name="爱丽丝",
        phone="13800000000",
        status=UserStatus.PENDING,
        must_change_password=False,
    )

    assert user.id > 0
    assert user.status is UserStatus.PENDING
    assert user.created_at is not None and user.updated_at is not None

    by_id = await repo.get_by_id(user.id)
    by_name = await repo.get_by_username("alice")
    assert by_id == user
    assert by_name == user
    # MySQL utf8mb4_0900_ai_ci 排序规则：用户名大小写不敏感
    assert await repo.get_by_username("ALICE") == user
    assert await repo.get_by_username_exists("alice") is True
    assert await repo.get_by_username_exists("ALICE") is True
    assert await repo.get_by_username_exists("bob") is False

    updated = await repo.update(
        replace(user, real_name="爱丽丝-改", status=UserStatus.ACTIVE, phone="13900000000")
    )
    assert updated.real_name == "爱丽丝-改"
    assert updated.status is UserStatus.ACTIVE
    assert updated.phone == "13900000000"
    assert (await repo.get_by_id(user.id)) == updated


async def test_user_update_missing_raises_not_found(session: AsyncSession) -> None:
    repo = SqlAlchemyUserRepository(session)
    ghost = User(
        id=999999,
        username="ghost",
        password_hash="x",
        real_name="幽灵",
        phone=None,
        status=UserStatus.ACTIVE,
        must_change_password=False,
        created_at=None,  # type: ignore[arg-type]
        updated_at=None,  # type: ignore[arg-type]
    )

    with pytest.raises(DomainError) as exc_info:
        await repo.update(ghost)
    assert exc_info.value.code == ErrorCode.NOT_FOUND


async def test_user_list_paged_filters_and_escapes_like(session: AsyncSession) -> None:
    repo = SqlAlchemyUserRepository(session)
    await _create_user(session, "alice", status=UserStatus.PENDING, real_name="爱丽丝")
    await _create_user(session, "bob", status=UserStatus.ACTIVE, real_name="鲍勃")
    await _create_user(session, "charlie", status=UserStatus.ACTIVE, real_name="查理")
    await _create_user(session, "pct", status=UserStatus.ACTIVE, real_name="100%测试_人")

    page1 = await repo.list_paged(page=1, page_size=2)
    assert page1.total == 4
    assert [u.username for u in page1.items] == ["alice", "bob"]
    assert page1.page == 1 and page1.page_size == 2

    page2 = await repo.list_paged(page=2, page_size=2)
    assert [u.username for u in page2.items] == ["charlie", "pct"]

    active = await repo.list_paged(page=1, page_size=10, status=UserStatus.ACTIVE)
    assert active.total == 3
    assert {u.username for u in active.items} == {"bob", "charlie", "pct"}

    by_keyword = await repo.list_paged(page=1, page_size=10, keyword="li")
    assert {u.username for u in by_keyword.items} == {"alice", "charlie"}

    by_real_name = await repo.list_paged(page=1, page_size=10, keyword="查理")
    assert [u.username for u in by_real_name.items] == ["charlie"]

    # LIKE 通配符按字面量匹配，不会把 % / _ 当通配符
    pct = await repo.list_paged(page=1, page_size=10, keyword="%")
    assert [u.username for u in pct.items] == ["pct"]
    underscore = await repo.list_paged(page=1, page_size=10, keyword="测试_")
    assert [u.username for u in underscore.items] == ["pct"]


async def test_set_roles_replaces_and_get_roles_for_user(session: AsyncSession) -> None:
    user_repo = SqlAlchemyUserRepository(session)
    role_repo = SqlAlchemyRoleRepository(session)
    p_view = await _add_permission(session, "archive:view", "合同档案查询")
    role_business = await _add_role(session, RoleCode.BUSINESS.value, "业务人员")
    role_claims = await _add_role(session, RoleCode.CLAIMS.value, "理赔人员")
    await role_repo.replace_role_permissions(role_business.id, [p_view.id])

    user = await _create_user(session)

    await user_repo.set_roles(user.id, [role_business.id, role_claims.id, role_business.id])
    roles = await role_repo.get_roles_for_user(user.id)
    assert [r.code for r in roles] == ["business", "claims"]
    business_entity = next(r for r in roles if r.code == "business")
    assert business_entity.permission_ids == (p_view.id,)
    assert business_entity.is_builtin is True

    await user_repo.set_roles(user.id, [role_claims.id])
    roles_after = await role_repo.get_roles_for_user(user.id)
    assert [r.code for r in roles_after] == ["claims"]

    await user_repo.set_roles(user.id, [])
    assert await role_repo.get_roles_for_user(user.id) == []


async def test_set_roles_with_unknown_role_raises_integrity_error(
    session: AsyncSession,
) -> None:
    user_repo = SqlAlchemyUserRepository(session)
    user = await _create_user(session)

    with pytest.raises(IntegrityError):
        await user_repo.set_roles(user.id, [987654])
    await session.rollback()


async def test_permission_union_across_multiple_roles(session: AsyncSession) -> None:
    role_repo = SqlAlchemyRoleRepository(session)
    perm_repo = SqlAlchemyPermissionRepository(session)
    user_repo = SqlAlchemyUserRepository(session)

    p_view = await _add_permission(session, "archive:view", "合同档案查询")
    p_create = await _add_permission(session, "archive:create", "业务登记与上传")
    p_stats = await _add_permission(session, "stats:view", "统计看板")
    role_business = await _add_role(session, RoleCode.BUSINESS.value, "业务人员")
    role_claims = await _add_role(session, RoleCode.CLAIMS.value, "理赔人员")
    await role_repo.replace_role_permissions(role_business.id, [p_view.id, p_create.id])
    await role_repo.replace_role_permissions(role_claims.id, [p_view.id, p_stats.id])

    multi_user = await _create_user(session, "multi")
    await user_repo.set_roles(multi_user.id, [role_business.id, role_claims.id])
    single_user = await _create_user(session, "single")
    await user_repo.set_roles(single_user.id, [role_business.id])
    no_role_user = await _create_user(session, "norole")

    assert await perm_repo.get_permission_codes_for_user(multi_user.id) == frozenset(
        {"archive:view", "archive:create", "stats:view"}
    )
    assert await perm_repo.get_permission_codes_for_user(single_user.id) == frozenset(
        {"archive:view", "archive:create"}
    )
    assert await perm_repo.get_permission_codes_for_user(no_role_user.id) == frozenset()


async def test_admin_role_always_gets_all_permissions(session: AsyncSession) -> None:
    role_repo = SqlAlchemyRoleRepository(session)
    perm_repo = SqlAlchemyPermissionRepository(session)
    user_repo = SqlAlchemyUserRepository(session)

    p1 = await _add_permission(session, "archive:view", "合同档案查询")
    p2 = await _add_permission(session, "stats:view", "统计看板", module="统计")
    p3 = await _add_permission(session, "audit:view", "审计日志查询", module="系统管理")
    admin_role = await _add_role(session, RoleCode.ADMIN.value, "管理员")
    # 故意只给 admin 角色挂一个权限点，验证仓储层仍返回全部权限点
    await role_repo.replace_role_permissions(admin_role.id, [p1.id])
    business_role = await _add_role(session, RoleCode.BUSINESS.value, "业务人员")
    await role_repo.replace_role_permissions(business_role.id, [p2.id])

    admin_user = await _create_user(session, "root")
    await user_repo.set_roles(admin_user.id, [admin_role.id])
    mixed_user = await _create_user(session, "mixed")
    await user_repo.set_roles(mixed_user.id, [admin_role.id, business_role.id])

    expected = frozenset({p1.code, p2.code, p3.code})
    assert await perm_repo.get_permission_codes_for_user(admin_user.id) == expected
    assert await perm_repo.get_permission_codes_for_user(mixed_user.id) == expected


async def test_replace_role_permissions_is_full_replacement(session: AsyncSession) -> None:
    role_repo = SqlAlchemyRoleRepository(session)
    perm_repo = SqlAlchemyPermissionRepository(session)

    p1 = await _add_permission(session, "archive:view", "合同档案查询", sort_order=1)
    p2 = await _add_permission(session, "archive:create", "业务登记与上传", sort_order=2)
    p3 = await _add_permission(session, "stats:view", "统计看板", module="统计", sort_order=1)
    role = await _add_role(session, RoleCode.BUSINESS.value, "业务人员")
    admin_role = await _add_role(session, RoleCode.ADMIN.value, "管理员")

    await role_repo.replace_role_permissions(role.id, [p1.id, p2.id])
    await role_repo.replace_role_permissions(admin_role.id, [p3.id])

    replaced = await role_repo.get_by_id(role.id)
    assert replaced is not None
    assert replaced.permission_ids == (p1.id, p2.id)

    # 全量替换：传 [p3, p1, p1] → 只剩 (p1, p3)，去重
    await role_repo.replace_role_permissions(role.id, [p3.id, p1.id, p1.id])
    after = await role_repo.get_by_id(role.id)
    assert after is not None
    assert after.permission_ids == (p1.id, p3.id)

    # 角色列表包含权限点；按 id 升序
    roles = await role_repo.list_roles_with_permissions()
    assert [r.id for r in roles] == [role.id, admin_role.id]
    assert roles[0].permission_ids == (p1.id, p3.id)
    assert roles[1].permission_ids == (p3.id,)

    by_code = await role_repo.get_by_code("business")
    assert by_code is not None and by_code.id == role.id
    by_ids = await role_repo.get_by_ids([admin_role.id, role.id])
    assert [r.id for r in by_ids] == [role.id, admin_role.id]

    # 全部清空
    await role_repo.replace_role_permissions(role.id, [])
    cleared = await role_repo.get_by_id(role.id)
    assert cleared is not None and cleared.permission_ids == ()

    # 权限点查询：排序与按 id 批量查询
    all_perms = await perm_repo.list_all()
    assert [p.code for p in all_perms] == ["archive:view", "archive:create", "stats:view"]
    some = await perm_repo.list_by_ids([p3.id, p1.id, 999999])
    assert [p.id for p in some] == [p1.id, p3.id]
    assert await perm_repo.list_by_ids([]) == []
    assert await role_repo.get_by_id(999999) is None
    assert await role_repo.get_by_code("unknown") is None


async def test_count_active_admins(session: AsyncSession) -> None:
    user_repo = SqlAlchemyUserRepository(session)
    admin_role = await _add_role(session, RoleCode.ADMIN.value, "管理员")
    business_role = await _add_role(session, RoleCode.BUSINESS.value, "业务人员")

    admin_a = await _create_user(session, "admin-a", status=UserStatus.ACTIVE)
    admin_b = await _create_user(session, "admin-b", status=UserStatus.ACTIVE)
    admin_disabled = await _create_user(session, "admin-off", status=UserStatus.DISABLED)
    normal = await _create_user(session, "normal", status=UserStatus.ACTIVE)
    await user_repo.set_roles(admin_a.id, [admin_role.id])
    await user_repo.set_roles(admin_b.id, [admin_role.id])
    await user_repo.set_roles(admin_disabled.id, [admin_role.id])
    await user_repo.set_roles(normal.id, [business_role.id])

    assert await user_repo.count_active_admins() == 2

    # 同一用户挂多个角色（含 admin）只计一次
    await user_repo.set_roles(admin_b.id, [admin_role.id, business_role.id])
    assert await user_repo.count_active_admins() == 2

    await user_repo.update(replace(admin_b, status=UserStatus.DISABLED))
    assert await user_repo.count_active_admins() == 1

    await user_repo.set_roles(admin_a.id, [])
    assert await user_repo.count_active_admins() == 0

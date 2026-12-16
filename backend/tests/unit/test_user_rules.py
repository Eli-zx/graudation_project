"""用户管理与角色权限应用服务单元测试（Fake 仓储，不触达 IO）。"""

from __future__ import annotations

import pytest

from app.core.deps import Actor
from app.core.security import hash_password, verify_password
from app.domain.entities import Permission, Role, User
from app.domain.enums import (
    AuditAction,
    PermissionCode,
    RoleCode,
    UserStatus,
)
from app.domain.errors import DomainError, ErrorCode
from app.services import role_service, user_service
from app.services.user_service import UserUpdate
from tests.fakes import (
    FakeSession,
    InMemoryAuditRepository,
    InMemoryPermissionRepository,
    InMemoryRoleRepository,
    InMemoryUserRepository,
)

PERMISSIONS = [
    Permission(1, PermissionCode.ARCHIVE_VIEW.value, "合同档案查询", "归档业务", "menu", 1),
    Permission(
        2, PermissionCode.ARCHIVE_CREATE.value, "业务登记与上传", "归档业务", "menu", 2
    ),
    Permission(3, PermissionCode.STATS_VIEW.value, "统计看板", "统计", "menu", 1),
]


def _role(role_id: int, code: str, name: str, permission_ids: tuple[int, ...]) -> Role:
    return Role(
        id=role_id,
        code=code,
        name=name,
        description=None,
        is_builtin=True,
        permission_ids=permission_ids,
    )


def _build_repos() -> tuple[
    InMemoryUserRepository,
    InMemoryRoleRepository,
    InMemoryPermissionRepository,
    InMemoryAuditRepository,
]:
    user_repo = InMemoryUserRepository()
    role_repo = InMemoryRoleRepository(
        [
            _role(1, RoleCode.BUSINESS.value, "业务人员", (1, 2)),
            _role(2, RoleCode.CLAIMS.value, "理赔人员", (1,)),
            _role(3, RoleCode.ADMIN.value, "管理员", (1, 2, 3)),
        ]
    )
    user_repo.role_code_by_id = {
        1: RoleCode.BUSINESS.value,
        2: RoleCode.CLAIMS.value,
        3: RoleCode.ADMIN.value,
    }
    perm_repo = InMemoryPermissionRepository(permissions=PERMISSIONS)
    audit_repo = InMemoryAuditRepository()
    return user_repo, role_repo, perm_repo, audit_repo


async def _seed_user(
    user_repo: InMemoryUserRepository,
    role_repo: InMemoryRoleRepository,
    *,
    username: str,
    role_ids: tuple[int, ...] = (),
    status: UserStatus = UserStatus.ACTIVE,
    must_change_password: bool = False,
    password: str = "Initial123",
) -> User:
    user = await user_repo.create(
        username=username,
        password_hash=await hash_password(password),
        real_name=f"用户{username}",
        phone=None,
        status=status,
        must_change_password=must_change_password,
    )
    await user_repo.set_roles(user.id, list(role_ids))
    role_repo.set_user_role_ids(user.id, list(role_ids))
    return user


def _actor(actor_id: int = 999, username: str = "operator") -> Actor:
    return Actor(
        id=actor_id,
        username=username,
        real_name="操作员",
        permissions=frozenset({PermissionCode.USER_MANAGE.value}),
    )


async def test_create_user_success() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    actor = _actor()

    item = await user_service.create_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=actor,
        username=" newuser ",
        password="Abcd1234",
        real_name=" 张三 ",
        phone="   ",
        role_ids=[1, 2, 2],
        ip_address="127.0.0.1",
        request_id="req-1",
    )

    assert item.user.username == "newuser"
    assert item.user.real_name == "张三"
    assert item.user.phone is None
    assert item.user.status is UserStatus.ACTIVE
    assert item.user.must_change_password is True
    assert item.user.password_hash != "Abcd1234"
    assert [role.id for role in item.roles] == [1, 2]
    assert user_repo.role_ids[item.user.id] == [1, 2]
    assert session.savepoints == 1
    assert session.commits == 1
    log = audit_repo.records[0]
    assert log.action is AuditAction.USER_CREATE
    assert log.user_id == actor.id
    assert log.detail == {
        "role_codes": ["business", "claims"],
        "must_change_password": True,
    }


async def test_create_user_duplicate_username() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    await _seed_user(user_repo, role_repo, username="alice")

    with pytest.raises(DomainError) as exc_info:
        await user_service.create_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            username="ALICE",
            password="Abcd1234",
            real_name="张三",
            phone=None,
            role_ids=[1],
        )

    assert exc_info.value.code == ErrorCode.USERNAME_EXISTS
    assert session.commits == 0
    assert audit_repo.records == []


@pytest.mark.parametrize(
    ("username", "password", "real_name", "phone", "role_ids", "field"),
    [
        ("newuser", "12345678", "张三", None, [1], "password"),
        ("newuser", "Abcd1234", "张三", "badphone", [1], "phone"),
        ("newuser", "Abcd1234", "   ", None, [1], "real_name"),
        ("newuser", "Abcd1234", "张三", None, [], "role_ids"),
        ("newuser", "Abcd1234", "张三", None, [999], "role_ids"),
    ],
)
async def test_create_user_validation_errors(
    username: str,
    password: str,
    real_name: str,
    phone: str | None,
    role_ids: list[int],
    field: str,
) -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()

    with pytest.raises(DomainError) as exc_info:
        await user_service.create_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            username=username,
            password=password,
            real_name=real_name,
            phone=phone,
            role_ids=role_ids,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert field in {e["field"] for e in exc_info.value.errors}
    assert session.commits == 0


async def test_update_user_profile_and_phone_clear() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    target = await _seed_user(
        user_repo, role_repo, username="alice", role_ids=(1,), must_change_password=True
    )

    updated = await user_service.update_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        user_id=target.id,
        update=UserUpdate(real_name=" 爱丽丝 ", phone="13900001111"),
    )

    assert updated.user.real_name == "爱丽丝"
    assert updated.user.phone == "13900001111"
    assert updated.user.must_change_password is True  # 不在更新字段中，保持不变
    assert audit_repo.records[-1].action is AuditAction.USER_UPDATE
    assert audit_repo.records[-1].detail == {"changed": ["real_name", "phone"]}

    cleared = await user_service.update_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        user_id=target.id,
        update=UserUpdate(clear_phone=True),
    )
    assert cleared.user.phone is None
    assert audit_repo.records[-1].detail == {"changed": ["phone"]}
    assert session.commits == 2


async def test_update_user_requires_role_when_active() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    target = await _seed_user(user_repo, role_repo, username="alice", role_ids=(1,))

    with pytest.raises(DomainError) as exc_info:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=target.id,
            update=UserUpdate(role_ids=()),
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "role_ids"

    # 同时停用则允许清空角色
    disabled = await user_service.update_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        user_id=target.id,
        update=UserUpdate(role_ids=(), status=UserStatus.DISABLED),
    )
    assert disabled.user.status is UserStatus.DISABLED
    assert disabled.roles == ()


async def test_update_user_invalid_role_and_missing_user() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    target = await _seed_user(user_repo, role_repo, username="alice", role_ids=(1,))

    with pytest.raises(DomainError) as invalid_role:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=target.id,
            update=UserUpdate(role_ids=(1, 999)),
        )
    assert invalid_role.value.code == ErrorCode.VALIDATION_ERROR

    with pytest.raises(DomainError) as missing:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=123456,
            update=UserUpdate(real_name="无人"),
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


async def test_update_user_cannot_disable_self() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    target = await _seed_user(user_repo, role_repo, username="admin1", role_ids=(3,))

    with pytest.raises(DomainError) as exc_info:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(actor_id=target.id, username="admin1"),
            user_id=target.id,
            update=UserUpdate(status=UserStatus.DISABLED),
        )

    assert exc_info.value.code == ErrorCode.CANNOT_DISABLE_SELF
    assert session.commits == 0


async def test_update_user_last_admin_protected() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    sole_admin = await _seed_user(user_repo, role_repo, username="admin1", role_ids=(3,))

    # 非管理员操作者尝试移除唯一启用管理员的 admin 角色
    with pytest.raises(DomainError) as exc_info:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(actor_id=999),
            user_id=sole_admin.id,
            update=UserUpdate(role_ids=(1,)),
        )
    assert exc_info.value.code == ErrorCode.LAST_ADMIN_PROTECTED

    # 再用停用方式尝试移除唯一启用管理员
    with pytest.raises(DomainError) as disable_exc:
        await user_service.update_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(actor_id=999),
            user_id=sole_admin.id,
            update=UserUpdate(status=UserStatus.DISABLED),
        )
    assert disable_exc.value.code == ErrorCode.LAST_ADMIN_PROTECTED

    # 存在第二个启用管理员时允许降级
    await _seed_user(user_repo, role_repo, username="admin2", role_ids=(3,))
    demoted = await user_service.update_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=_actor(actor_id=999),
        user_id=sole_admin.id,
        update=UserUpdate(role_ids=(1,)),
    )
    assert [role.id for role in demoted.roles] == [1]


async def test_approve_user_rules() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    pending = await _seed_user(
        user_repo, role_repo, username="pending1", status=UserStatus.PENDING
    )

    with pytest.raises(DomainError) as empty_roles:
        await user_service.approve_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=pending.id,
            role_ids=[],
        )
    assert empty_roles.value.code == ErrorCode.VALIDATION_ERROR

    with pytest.raises(DomainError) as bad_role:
        await user_service.approve_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=pending.id,
            role_ids=[999],
        )
    assert bad_role.value.code == ErrorCode.VALIDATION_ERROR

    approved = await user_service.approve_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        user_id=pending.id,
        role_ids=[1],
    )
    assert approved.user.status is UserStatus.ACTIVE
    assert [role.id for role in approved.roles] == [1]
    assert user_repo.role_ids[pending.id] == [1]
    assert audit_repo.records[-1].action is AuditAction.USER_APPROVE
    assert audit_repo.records[-1].detail == {"role_ids": [1], "role_codes": ["business"]}

    with pytest.raises(DomainError) as not_pending:
        await user_service.approve_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=pending.id,
            role_ids=[1],
        )
    assert not_pending.value.code == ErrorCode.USER_NOT_PENDING

    with pytest.raises(DomainError) as missing:
        await user_service.approve_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=123456,
            role_ids=[1],
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


async def test_reset_password_rules() -> None:
    session = FakeSession()
    user_repo, role_repo, _, audit_repo = _build_repos()
    target = await _seed_user(user_repo, role_repo, username="alice", role_ids=(1,))

    with pytest.raises(DomainError) as weak:
        await user_service.reset_password(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=target.id,
            new_password="12345678",
        )
    assert weak.value.code == ErrorCode.VALIDATION_ERROR
    assert weak.value.errors
    assert weak.value.errors[0]["field"] == "password"

    await user_service.reset_password(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        user_id=target.id,
        new_password="ResetPass123",
    )
    updated = await user_repo.get_by_id(target.id)
    assert updated is not None
    assert updated.must_change_password is True
    assert await verify_password("ResetPass123", updated.password_hash) is True
    assert audit_repo.records[-1].action is AuditAction.USER_RESET_PASSWORD
    assert session.commits == 1

    with pytest.raises(DomainError) as missing:
        await user_service.reset_password(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            user_id=123456,
            new_password="ResetPass123",
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


async def test_list_users_and_detail() -> None:
    user_repo, role_repo, _, _ = _build_repos()
    alice = await _seed_user(
        user_repo, role_repo, username="alice", role_ids=(1,), status=UserStatus.PENDING
    )
    bob = await _seed_user(user_repo, role_repo, username="bob", role_ids=(2,))
    carol = await _seed_user(user_repo, role_repo, username="carol", role_ids=(1, 2))

    page1 = await user_service.list_users(
        user_repo=user_repo, role_repo=role_repo, page=1, page_size=2
    )
    assert page1.total == 3
    assert [item.user.username for item in page1.items] == ["alice", "bob"]
    assert [role.code for role in page1.items[0].roles] == ["business"]

    active = await user_service.list_users(
        user_repo=user_repo,
        role_repo=role_repo,
        page=1,
        page_size=10,
        status=UserStatus.ACTIVE,
    )
    assert {item.user.username for item in active.items} == {"bob", "carol"}

    keyword = await user_service.list_users(
        user_repo=user_repo, role_repo=role_repo, page=1, page_size=10, keyword="bo"
    )
    assert [item.user.username for item in keyword.items] == ["bob"]

    detail = await user_service.get_user_detail(
        user_repo=user_repo, role_repo=role_repo, user_id=carol.id
    )
    assert detail.user.id == carol.id
    assert {role.code for role in detail.roles} == {"business", "claims"}

    with pytest.raises(DomainError) as missing:
        await user_service.get_user_detail(
            user_repo=user_repo, role_repo=role_repo, user_id=alice.id + bob.id + 100
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


async def test_list_roles_admin_shows_all_permissions() -> None:
    _, role_repo, perm_repo, _ = _build_repos()
    # 故意把 admin 角色存成只有 1 个权限点
    await role_repo.replace_role_permissions(3, [1])

    roles = await role_service.list_roles(role_repo=role_repo, permission_repo=perm_repo)
    by_code = {item.role.code: item for item in roles}

    assert by_code["admin"].permission_ids == (1, 2, 3)
    assert set(by_code["admin"].permission_codes) == {
        "archive:view",
        "archive:create",
        "stats:view",
    }
    assert by_code["business"].permission_ids == (1, 2)
    assert by_code["business"].permission_codes == (
        "archive:view",
        "archive:create",
    )

    permissions = await role_service.list_permissions(permission_repo=perm_repo)
    assert [p.id for p in permissions] == [1, 2, 3]


async def test_set_role_permissions_success_and_audit() -> None:
    session = FakeSession()
    _, role_repo, perm_repo, audit_repo = _build_repos()

    item = await role_service.set_role_permissions(
        session,  # type: ignore[arg-type]
        role_repo=role_repo,
        permission_repo=perm_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        role_id=1,
        permission_ids=[3, 2, 2],
        ip_address="127.0.0.1",
        request_id="req-role",
    )

    assert item.permission_ids == (2, 3)
    assert item.permission_codes == ("archive:create", "stats:view")
    stored = await role_repo.get_by_id(1)
    assert stored is not None
    assert stored.permission_ids == (2, 3)
    log = audit_repo.records[-1]
    assert log.action is AuditAction.ROLE_PERMISSIONS_UPDATE
    assert log.detail == {"added": ["stats:view"], "removed": ["archive:view"]}
    assert session.commits == 1

    cleared = await role_service.set_role_permissions(
        session,  # type: ignore[arg-type]
        role_repo=role_repo,
        permission_repo=perm_repo,
        audit_repo=audit_repo,
        actor=_actor(),
        role_id=1,
        permission_ids=[],
    )
    assert cleared.permission_ids == ()
    assert cleared.permission_codes == ()


async def test_set_role_permissions_errors() -> None:
    session = FakeSession()
    _, role_repo, perm_repo, audit_repo = _build_repos()

    with pytest.raises(DomainError) as admin_err:
        await role_service.set_role_permissions(
            session,  # type: ignore[arg-type]
            role_repo=role_repo,
            permission_repo=perm_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            role_id=3,
            permission_ids=[1],
        )
    assert admin_err.value.code == ErrorCode.ADMIN_ROLE_IMMUTABLE

    with pytest.raises(DomainError) as invalid:
        await role_service.set_role_permissions(
            session,  # type: ignore[arg-type]
            role_repo=role_repo,
            permission_repo=perm_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            role_id=1,
            permission_ids=[1, 999],
        )
    assert invalid.value.code == ErrorCode.VALIDATION_ERROR
    assert invalid.value.errors
    assert invalid.value.errors[0]["field"] == "permission_ids"

    with pytest.raises(DomainError) as missing:
        await role_service.set_role_permissions(
            session,  # type: ignore[arg-type]
            role_repo=role_repo,
            permission_repo=perm_repo,
            audit_repo=audit_repo,
            actor=_actor(),
            role_id=999,
            permission_ids=[1],
        )
    assert missing.value.code == ErrorCode.NOT_FOUND
    assert session.commits == 0
    assert audit_repo.records == []

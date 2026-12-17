"""认证应用服务单元测试（Fake 仓储 + Fake 会话，不触达 IO）。"""

from __future__ import annotations

import pytest

from app.core.deps import Actor
from app.core.security import decode_access_token, hash_password, verify_password
from app.domain.entities import Role, User
from app.domain.enums import (
    AuditAction,
    AuditResult,
    RoleCode,
    UserStatus,
)
from app.domain.errors import AuthError, DomainError, ErrorCode
from app.services import auth_service
from app.services.auth_service import build_menus
from tests.fakes import (
    FakeSession,
    InMemoryAuditRepository,
    InMemoryPermissionRepository,
    InMemoryRoleRepository,
    InMemoryUserRepository,
)

JWT_SECRET = "unit-test-jwt-secret-0123456789abcdef"
OLD_PASSWORD = "OldPass123"
NEW_PASSWORD = "NewPass456"


def _role(role_id: int, code: str, name: str) -> Role:
    return Role(id=role_id, code=code, name=name, description=None, is_builtin=True)


async def _seed_user(
    user_repo: InMemoryUserRepository,
    *,
    username: str = "alice",
    password: str = OLD_PASSWORD,
    status: UserStatus = UserStatus.ACTIVE,
    must_change_password: bool = False,
) -> User:
    return await user_repo.create(
        username=username,
        password_hash=await hash_password(password),
        real_name="爱丽丝",
        phone="13800000000",
        status=status,
        must_change_password=must_change_password,
    )


async def test_register_user_success() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()

    user = await auth_service.register_user(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        audit_repo=audit_repo,
        username="  new_user ",
        password="Abcd1234",
        real_name=" 张三 ",
        phone="   ",
        ip_address="127.0.0.1",
        request_id="req-1",
    )

    assert user.username == "new_user"
    assert user.real_name == "张三"
    assert user.phone is None
    assert user.status is UserStatus.PENDING
    assert user.must_change_password is False
    assert user.password_hash.startswith("$2b$12$")
    assert user.password_hash != "Abcd1234"
    assert session.savepoints == 1
    assert session.commits == 1
    assert len(audit_repo.records) == 1
    log = audit_repo.records[0]
    assert log.action is AuditAction.REGISTER
    assert log.result is AuditResult.SUCCESS
    assert log.user_id is None
    assert log.username == "new_user"
    assert log.ip_address == "127.0.0.1"
    assert log.request_id == "req-1"


async def test_register_duplicate_username_rejected() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    await _seed_user(user_repo)

    with pytest.raises(DomainError) as exc_info:
        await auth_service.register_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            audit_repo=audit_repo,
            username="ALICE",
            password="Abcd1234",
            real_name="另一人",
            phone=None,
        )

    assert exc_info.value.code == ErrorCode.USERNAME_EXISTS
    assert session.commits == 0
    assert audit_repo.records == []


async def test_register_unique_conflict_on_create_mapped() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    user_repo.raise_integrity_on_create = True
    audit_repo = InMemoryAuditRepository()

    with pytest.raises(DomainError) as exc_info:
        await auth_service.register_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            audit_repo=audit_repo,
            username="newuser",
            password="Abcd1234",
            real_name="张三",
            phone=None,
        )

    assert exc_info.value.code == ErrorCode.USERNAME_EXISTS
    assert session.savepoints == 1
    assert session.commits == 0
    assert audit_repo.records == []


@pytest.mark.parametrize(
    ("username", "password", "real_name", "phone", "expected_field"),
    [
        ("ab", "Abcd1234", "张三", None, "username"),
        ("bad name", "Abcd1234", "张三", None, "username"),
        ("gooduser", "abcdefgh", "张三", None, "password"),
        ("gooduser", "12345678", "张三", None, "password"),
        ("gooduser", "short1", "张三", None, "password"),
        ("gooduser", "Abcd1234", "张三", "12ab", "phone"),
        ("gooduser", "Abcd1234", "   ", None, "real_name"),
    ],
)
async def test_register_validation_errors(
    username: str,
    password: str,
    real_name: str,
    phone: str | None,
    expected_field: str,
) -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()

    with pytest.raises(DomainError) as exc_info:
        await auth_service.register_user(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            audit_repo=audit_repo,
            username=username,
            password=password,
            real_name=real_name,
            phone=phone,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert expected_field in {e["field"] for e in exc_info.value.errors}
    assert session.commits == 0


async def test_login_success_returns_token_and_profile() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    user = await _seed_user(user_repo)
    business_role = _role(1, RoleCode.BUSINESS.value, "业务人员")
    role_repo = InMemoryRoleRepository([business_role], {user.id: [1]})
    permission_repo = InMemoryPermissionRepository(
        {user.id: {"archive:view", "archive:create", "stats:view"}}
    )

    result = await auth_service.login(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=role_repo,
        permission_repo=permission_repo,
        audit_repo=audit_repo,
        username=" alice ",
        password=OLD_PASSWORD,
        secret_key=JWT_SECRET,
        expire_minutes=480,
        ip_address="127.0.0.1",
        request_id="req-login",
    )

    claims = decode_access_token(result.access_token, secret_key=JWT_SECRET)
    assert claims.user_id == user.id
    assert result.token_type == "bearer"
    assert result.must_change_password is False
    assert result.profile.username == "alice"
    assert result.profile.phone == "13800000000"
    assert result.profile.permissions == ("archive:create", "archive:view", "stats:view")
    assert [m.key for m in result.profile.menus] == [
        "archives",
        "policies",
        "registration",
        "stats",
    ]
    assert [r.code for r in result.profile.roles] == ["business"]
    assert session.commits == 1
    assert audit_repo.records[-1].action is AuditAction.LOGIN_SUCCESS
    assert audit_repo.records[-1].result is AuditResult.SUCCESS
    assert audit_repo.records[-1].user_id == user.id


async def test_login_wrong_password_records_failure_audit() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    user = await _seed_user(user_repo)
    role_repo = InMemoryRoleRepository()
    permission_repo = InMemoryPermissionRepository()

    with pytest.raises(AuthError) as exc_info:
        await auth_service.login(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=role_repo,
            permission_repo=permission_repo,
            audit_repo=audit_repo,
            username="alice",
            password="WrongPass1",
            secret_key=JWT_SECRET,
            expire_minutes=480,
        )

    assert exc_info.value.code == ErrorCode.AUTH_INVALID_CREDENTIALS
    assert len(audit_repo.records) == 1
    log = audit_repo.records[0]
    assert log.action is AuditAction.LOGIN_FAILURE
    assert log.result is AuditResult.FAILURE
    assert log.user_id == user.id
    assert log.detail == {"reason": "invalid_credentials"}
    assert session.commits == 1


async def test_login_unknown_user_same_error_and_audit() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()

    with pytest.raises(AuthError) as exc_info:
        await auth_service.login(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=InMemoryRoleRepository(),
            permission_repo=InMemoryPermissionRepository(),
            audit_repo=audit_repo,
            username="nobody",
            password="Whatever1",
            secret_key=JWT_SECRET,
            expire_minutes=480,
        )

    assert exc_info.value.code == ErrorCode.AUTH_INVALID_CREDENTIALS
    log = audit_repo.records[0]
    assert log.user_id is None
    assert log.username == "nobody"
    assert log.action is AuditAction.LOGIN_FAILURE
    assert log.detail == {"reason": "invalid_credentials"}
    assert session.commits == 1


@pytest.mark.parametrize(
    ("status", "expected_code", "reason"),
    [
        (UserStatus.PENDING, ErrorCode.USER_PENDING, "user_pending"),
        (UserStatus.DISABLED, ErrorCode.USER_DISABLED, "user_disabled"),
    ],
)
async def test_login_inactive_user_rejected_after_password_check(
    status: UserStatus, expected_code: ErrorCode, reason: str
) -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    await _seed_user(user_repo, status=status)

    with pytest.raises(AuthError) as exc_info:
        await auth_service.login(
            session,  # type: ignore[arg-type]
            user_repo=user_repo,
            role_repo=InMemoryRoleRepository(),
            permission_repo=InMemoryPermissionRepository(),
            audit_repo=audit_repo,
            username="alice",
            password=OLD_PASSWORD,
            secret_key=JWT_SECRET,
            expire_minutes=480,
        )

    assert exc_info.value.code == expected_code
    assert audit_repo.records[0].action is AuditAction.LOGIN_FAILURE
    assert audit_repo.records[0].detail == {"reason": reason}
    assert session.commits == 1


async def test_login_returns_must_change_password_flag() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    await _seed_user(user_repo, must_change_password=True)

    result = await auth_service.login(
        session,  # type: ignore[arg-type]
        user_repo=user_repo,
        role_repo=InMemoryRoleRepository(),
        permission_repo=InMemoryPermissionRepository(),
        audit_repo=audit_repo,
        username="alice",
        password=OLD_PASSWORD,
        secret_key=JWT_SECRET,
        expire_minutes=480,
    )

    assert result.must_change_password is True
    assert result.profile.must_change_password is True
    assert result.profile.permissions == ()
    assert result.profile.menus == ()


def test_get_me_builds_profile_from_actor() -> None:
    business = _role(1, RoleCode.BUSINESS.value, "业务人员")
    actor = Actor(
        id=5,
        username="alice",
        real_name="爱丽丝",
        roles=(business,),
        permissions=frozenset({"archive:view"}),
        must_change_password=True,
        phone="13800000000",
    )

    profile = auth_service.get_me(actor)

    assert profile.id == 5
    assert profile.username == "alice"
    assert profile.phone == "13800000000"
    assert profile.must_change_password is True
    assert profile.permissions == ("archive:view",)
    assert [m.key for m in profile.menus] == ["archives", "policies"]


def test_admin_role_gets_all_menus() -> None:
    admin = _role(4, RoleCode.ADMIN.value, "管理员")
    actor = Actor(
        id=1, username="root", real_name="管理员", roles=(admin,), permissions=frozenset()
    )

    profile = auth_service.get_me(actor)

    assert [m.key for m in profile.menus] == [
        "archives",
        "policies",
        "registration",
        "stats",
        "users",
        "roles",
        "products",
        "audit",
    ]


def test_build_menus_filters_by_permissions() -> None:
    assert [m.key for m in build_menus(frozenset({"archive:view", "user:manage"}))] == [
        "archives",
        "policies",
        "users",
    ]
    assert build_menus(frozenset()) == ()


async def test_change_password_success() -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    user = await _seed_user(user_repo, must_change_password=True)
    actor = Actor(
        id=user.id,
        username=user.username,
        real_name=user.real_name,
        must_change_password=True,
    )

    await auth_service.change_password(
        session,  # type: ignore[arg-type]
        actor=actor,
        user_repo=user_repo,
        audit_repo=audit_repo,
        old_password=OLD_PASSWORD,
        new_password=NEW_PASSWORD,
        ip_address="127.0.0.1",
        request_id="req-pwd",
    )

    updated = await user_repo.get_by_id(user.id)
    assert updated is not None
    assert updated.must_change_password is False
    assert updated.password_hash != user.password_hash
    assert await verify_password(NEW_PASSWORD, updated.password_hash) is True
    assert await verify_password(OLD_PASSWORD, updated.password_hash) is False
    assert audit_repo.records[-1].action is AuditAction.PASSWORD_CHANGE
    assert audit_repo.records[-1].user_id == user.id
    assert session.commits == 1


@pytest.mark.parametrize(
    ("old_password", "new_password", "expected_field"),
    [
        ("WrongOld1", NEW_PASSWORD, "old_password"),
        (OLD_PASSWORD, OLD_PASSWORD, "new_password"),
        (OLD_PASSWORD, "abcdefgh", "password"),
        (OLD_PASSWORD, "short1", "password"),
    ],
)
async def test_change_password_validation_errors(
    old_password: str, new_password: str, expected_field: str
) -> None:
    session = FakeSession()
    user_repo = InMemoryUserRepository()
    audit_repo = InMemoryAuditRepository()
    user = await _seed_user(user_repo)
    actor = Actor(id=user.id, username=user.username, real_name=user.real_name)

    with pytest.raises(DomainError) as exc_info:
        await auth_service.change_password(
            session,  # type: ignore[arg-type]
            actor=actor,
            user_repo=user_repo,
            audit_repo=audit_repo,
            old_password=old_password,
            new_password=new_password,
        )

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert expected_field in {e["field"] for e in exc_info.value.errors}
    unchanged = await user_repo.get_by_id(user.id)
    assert unchanged == user
    assert audit_repo.records == []
    assert session.commits == 0

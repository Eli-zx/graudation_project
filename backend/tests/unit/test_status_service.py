"""档案详情/编辑/删除/状态流转应用服务单元测试（Fake 仓储，不触达 IO）。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest

from app.core.deps import Actor
from app.domain.entities import ContractArchive
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResult,
    FileCategory,
    IdType,
    StatusAction,
    UserStatus,
)
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.services import archive_service
from app.services.archive_service import ArchiveUpdate
from tests.fakes import (
    FakeSession,
    FakeStorage,
    InMemoryArchiveRepository,
    InMemoryAuditRepository,
    InMemoryCustomerRepository,
    InMemoryInsuranceProductRepository,
    InMemoryPolicyRepository,
    InMemoryStatusLogRepository,
    InMemoryUserRepository,
)

BASE_TIME = datetime(2026, 1, 1, 9, 0, 0)


def _actor() -> Actor:
    return Actor(
        id=2,
        username="reviewer",
        real_name="审核员",
        permissions=frozenset(
            {"archive:view", "archive:update", "archive:delete", "archive:status"}
        ),
    )


class _Env:
    def __init__(self) -> None:
        self.session = FakeSession()
        self.users = InMemoryUserRepository()
        self.products = InMemoryInsuranceProductRepository()
        self.customers = InMemoryCustomerRepository()
        self.policies = InMemoryPolicyRepository()
        self.archives = InMemoryArchiveRepository()
        self.logs = InMemoryStatusLogRepository()
        self.audit = InMemoryAuditRepository()
        self.storage = FakeStorage()
        self.operator_id = 0
        self.reviewer_id = 0
        self.archive: ContractArchive


async def _make_env(
    *,
    status: ArchiveStatus = ArchiveStatus.PENDING_ARCHIVE,
    archived_at: datetime | None = None,
    preview_object_key: str | None = None,
    with_policy: bool = True,
    object_key: str = "contracts/2026/01/original",
    with_original_object: bool = True,
    seed_initial_log: bool = True,
) -> _Env:
    env = _Env()
    operator = await env.users.create(
        username="operator",
        password_hash="h",
        real_name="操作员",
        phone=None,
        status=UserStatus.ACTIVE,
        must_change_password=False,
    )
    reviewer = await env.users.create(
        username="reviewer",
        password_hash="h",
        real_name="审核员",
        phone=None,
        status=UserStatus.ACTIVE,
        must_change_password=False,
    )
    env.operator_id = operator.id
    env.reviewer_id = reviewer.id
    product = await env.products.create(code="TERM", name="定期寿险")
    holder = await env.customers.create(
        name="张三",
        id_type=IdType.ID_CARD,
        id_number_encrypted="enc-1",
        id_number_hash="a" * 64,
        id_number_masked="360***********1234",
        phone="13800000000",
        created_by=operator.id,
    )
    insured = await env.customers.create(
        name="李四",
        id_type=IdType.ID_CARD,
        id_number_encrypted="enc-2",
        id_number_hash="b" * 64,
        id_number_masked="110***********1234",
        phone=None,
        created_by=operator.id,
    )
    policy_id = 999
    if with_policy:
        policy = await env.policies.create(
            policy_number="P-0001",
            product_id=product.id,
            policyholder_id=holder.id,
            insured_id=insured.id,
            effective_date=date(2026, 1, 1),
            expiry_date=date(2027, 1, 1),
            remark=None,
            created_by=operator.id,
        )
        policy_id = policy.id

    archive = await env.archives.create(
        policy_id=policy_id,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename="contract.pdf",
        file_ext="pdf",
        mime_type="application/pdf",
        file_size=1024,
        sha256="c" * 64,
        object_key=object_key,
        status=status,
        registered_by=operator.id,
        registered_at=BASE_TIME,
        remark="原备注",
    )
    if archived_at is not None or preview_object_key is not None:
        archive = await env.archives.update(
            replace(
                archive,
                archived_at=archived_at if archived_at is not None else archive.archived_at,
                preview_object_key=preview_object_key,
            )
        )
    env.archive = archive
    if with_original_object:
        env.storage.objects[object_key] = (b"%PDF-1.4 sample", "application/pdf")
    if preview_object_key is not None:
        env.storage.objects[preview_object_key] = (b"%PDF-1.4 preview", "application/pdf")
    if seed_initial_log:
        await env.logs.create(
            archive_id=archive.id,
            from_status=None,
            to_status=ArchiveStatus.PENDING_ARCHIVE,
            action=StatusAction.REGISTER,
            reason=None,
            operator_id=operator.id,
            created_at=BASE_TIME,
        )
    return env


async def _change(
    env: _Env, action: StatusAction, reason: str | None = None
) -> ContractArchive:
    return await archive_service.change_status(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        action=action,
        reason=reason,
        actor=_actor(),
        archive_repo=env.archives,
        status_log_repo=env.logs,
        audit_repo=env.audit,
        ip_address="127.0.0.1",
        request_id="req-status",
    )


async def test_change_status_full_lifecycle_and_audit() -> None:
    env = await _make_env()

    correction = await _change(env, StatusAction.RETURN_CORRECTION, " 资料不全 ")
    assert correction.status is ArchiveStatus.PENDING_CORRECTION
    assert correction.archived_at is None
    newest = (await env.logs.list_by_archive(env.archive.id))[0]
    assert newest.from_status is ArchiveStatus.PENDING_ARCHIVE
    assert newest.to_status is ArchiveStatus.PENDING_CORRECTION
    assert newest.action is StatusAction.RETURN_CORRECTION
    assert newest.reason == "资料不全"
    assert newest.operator_id == 2
    assert env.audit.records[-1].action is AuditAction.ARCHIVE_STATUS
    assert env.audit.records[-1].detail == {
        "from": "pending_archive",
        "to": "pending_correction",
        "action": "return_correction",
    }

    resubmitted = await _change(env, StatusAction.RESUBMIT)
    assert resubmitted.status is ArchiveStatus.PENDING_ARCHIVE
    newest = (await env.logs.list_by_archive(env.archive.id))[0]
    assert newest.action is StatusAction.RESUBMIT
    assert newest.reason is None

    archived = await _change(env, StatusAction.ARCHIVE)
    assert archived.status is ArchiveStatus.ARCHIVED
    assert archived.archived_at is not None
    assert archived.archived_at == archived.updated_at
    assert env.audit.records[-1].detail == {
        "from": "pending_archive",
        "to": "archived",
        "action": "archive",
    }

    returned = await _change(env, StatusAction.RETURN_TO_PENDING, "退回重审")
    assert returned.status is ArchiveStatus.PENDING_ARCHIVE
    assert returned.archived_at is None
    newest = (await env.logs.list_by_archive(env.archive.id))[0]
    assert newest.from_status is ArchiveStatus.ARCHIVED
    assert newest.reason == "退回重审"

    archived_again = await _change(env, StatusAction.ARCHIVE)
    assert archived_again.archived_at is not None
    voided = await _change(env, StatusAction.VOID, "作废原因")
    assert voided.status is ArchiveStatus.VOIDED
    assert voided.archived_at is None

    logs = await env.logs.list_by_archive(env.archive.id)
    assert len(logs) == 7  # 初始 register + 6 次流转
    assert [log.action for log in logs] == [
        StatusAction.VOID,
        StatusAction.ARCHIVE,
        StatusAction.RETURN_TO_PENDING,
        StatusAction.ARCHIVE,
        StatusAction.RESUBMIT,
        StatusAction.RETURN_CORRECTION,
        StatusAction.REGISTER,
    ]
    assert env.session.commits == 6
    assert env.audit.records[-1].result is AuditResult.SUCCESS


@pytest.mark.parametrize(
    ("status", "archived_at", "action"),
    [
        (ArchiveStatus.PENDING_ARCHIVE, None, StatusAction.RETURN_CORRECTION),
        (ArchiveStatus.PENDING_ARCHIVE, None, StatusAction.VOID),
        (ArchiveStatus.ARCHIVED, BASE_TIME, StatusAction.RETURN_TO_PENDING),
        (ArchiveStatus.ARCHIVED, BASE_TIME, StatusAction.VOID),
    ],
)
@pytest.mark.parametrize("reason", [None, "", "   "])
async def test_reason_required_actions_reject_missing_reason(
    status: ArchiveStatus,
    archived_at: datetime | None,
    action: StatusAction,
    reason: str | None,
) -> None:
    env = await _make_env(status=status, archived_at=archived_at)

    with pytest.raises(DomainError) as exc_info:
        await _change(env, action, reason)

    assert exc_info.value.code == ErrorCode.REASON_REQUIRED
    assert exc_info.value.http_status == 422
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "reason"
    unchanged = await env.archives.get_by_id(env.archive.id)
    assert unchanged is not None and unchanged.status is status
    assert len(await env.logs.list_by_archive(env.archive.id)) == 1
    assert env.audit.records == []
    assert env.session.commits == 0


@pytest.mark.parametrize(
    ("status", "action"),
    [
        (ArchiveStatus.PENDING_ARCHIVE, StatusAction.RESUBMIT),
        (ArchiveStatus.PENDING_ARCHIVE, StatusAction.RETURN_TO_PENDING),
        (ArchiveStatus.PENDING_CORRECTION, StatusAction.ARCHIVE),
        (ArchiveStatus.PENDING_CORRECTION, StatusAction.RETURN_CORRECTION),
        (ArchiveStatus.PENDING_CORRECTION, StatusAction.RETURN_TO_PENDING),
        (ArchiveStatus.ARCHIVED, StatusAction.ARCHIVE),
        (ArchiveStatus.ARCHIVED, StatusAction.RESUBMIT),
        (ArchiveStatus.ARCHIVED, StatusAction.RETURN_CORRECTION),
        (ArchiveStatus.VOIDED, StatusAction.ARCHIVE),
        (ArchiveStatus.VOIDED, StatusAction.RESUBMIT),
        (ArchiveStatus.VOIDED, StatusAction.VOID),
    ],
)
async def test_invalid_transitions_rejected_without_side_effects(
    status: ArchiveStatus, action: StatusAction
) -> None:
    env = await _make_env(status=status, archived_at=None)
    reason = "原因" if action is not StatusAction.ARCHIVE else None

    with pytest.raises(DomainError) as exc_info:
        await _change(env, action, reason)

    assert exc_info.value.code == ErrorCode.ARCHIVE_INVALID_TRANSITION
    assert exc_info.value.http_status == 409
    unchanged = await env.archives.get_by_id(env.archive.id)
    assert unchanged is not None and unchanged.status is status
    assert len(await env.logs.list_by_archive(env.archive.id)) == 1
    assert env.audit.records == []
    assert env.session.commits == 0


async def test_register_action_and_long_reason_rejected() -> None:
    env = await _make_env()

    with pytest.raises(DomainError) as register_err:
        await _change(env, StatusAction.REGISTER)
    assert register_err.value.code == ErrorCode.VALIDATION_ERROR
    assert register_err.value.errors
    assert register_err.value.errors[0]["field"] == "action"

    with pytest.raises(DomainError) as long_reason:
        await _change(env, StatusAction.RETURN_CORRECTION, "长" * 501)
    assert long_reason.value.code == ErrorCode.VALIDATION_ERROR
    assert long_reason.value.errors
    assert long_reason.value.errors[0]["field"] == "reason"
    assert env.session.commits == 0


async def test_change_status_missing_archive_raises_not_found() -> None:
    env = await _make_env()
    env.archive = replace(env.archive, id=999999)

    with pytest.raises(DomainError) as exc_info:
        await _change(env, StatusAction.ARCHIVE)

    assert exc_info.value.code == ErrorCode.NOT_FOUND
    assert env.session.commits == 0


async def test_update_archive_rules() -> None:
    env = await _make_env()

    updated = await archive_service.update_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        update=ArchiveUpdate(
            contract_name=" 新合同名 ", category=FileCategory.ENDORSEMENT, remark="新备注"
        ),
        archive_repo=env.archives,
        audit_repo=env.audit,
    )
    assert updated.contract_name == "新合同名"
    assert updated.category is FileCategory.ENDORSEMENT
    assert updated.remark == "新备注"
    assert env.audit.records[-1].action is AuditAction.ARCHIVE_UPDATE
    assert env.audit.records[-1].detail == {
        "changed": ["contract_name", "category", "remark"]
    }
    assert env.session.commits == 1

    cleared = await archive_service.update_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        update=ArchiveUpdate(clear_remark=True),
        archive_repo=env.archives,
        audit_repo=env.audit,
    )
    assert cleared.remark is None
    assert env.audit.records[-1].detail == {"changed": ["remark"]}

    with pytest.raises(DomainError) as blank_name:
        await archive_service.update_archive(
            env.session,  # type: ignore[arg-type]
            archive_id=env.archive.id,
            actor=_actor(),
            update=ArchiveUpdate(contract_name="   "),
            archive_repo=env.archives,
            audit_repo=env.audit,
        )
    assert blank_name.value.code == ErrorCode.VALIDATION_ERROR
    assert blank_name.value.errors
    assert blank_name.value.errors[0]["field"] == "contract_name"

    with pytest.raises(DomainError) as missing:
        await archive_service.update_archive(
            env.session,  # type: ignore[arg-type]
            archive_id=999999,
            actor=_actor(),
            update=ArchiveUpdate(remark="x"),
            archive_repo=env.archives,
            audit_repo=env.audit,
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


@pytest.mark.parametrize(
    "status",
    [ArchiveStatus.ARCHIVED, ArchiveStatus.VOIDED],
)
async def test_update_archive_rejected_for_non_editable_status(
    status: ArchiveStatus,
) -> None:
    archived_at = BASE_TIME if status is ArchiveStatus.ARCHIVED else None
    env = await _make_env(status=status, archived_at=archived_at)

    with pytest.raises(DomainError) as exc_info:
        await archive_service.update_archive(
            env.session,  # type: ignore[arg-type]
            archive_id=env.archive.id,
            actor=_actor(),
            update=ArchiveUpdate(remark="不允许"),
            archive_repo=env.archives,
            audit_repo=env.audit,
        )

    assert exc_info.value.code == ErrorCode.ARCHIVE_NOT_EDITABLE
    assert exc_info.value.http_status == 409
    assert env.audit.records == []
    assert env.session.commits == 0


async def test_update_archive_allowed_in_pending_correction() -> None:
    env = await _make_env(status=ArchiveStatus.PENDING_CORRECTION)

    updated = await archive_service.update_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        update=ArchiveUpdate(remark="补正备注"),
        archive_repo=env.archives,
        audit_repo=env.audit,
    )

    assert updated.remark == "补正备注"


async def test_delete_archive_success_removes_db_logs_and_storage_objects() -> None:
    env = await _make_env(preview_object_key="previews/c.pdf")
    result = await archive_service.delete_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        archive_repo=env.archives,
        status_log_repo=env.logs,
        audit_repo=env.audit,
        storage=env.storage,
    )

    assert result is False
    assert await env.archives.get_by_id(env.archive.id) is None
    assert await env.logs.list_by_archive(env.archive.id) == []
    assert env.storage.objects == {}
    assert set(env.storage.removed_keys) == {
        "contracts/2026/01/original",
        "previews/c.pdf",
    }
    log = env.audit.records[-1]
    assert log.action is AuditAction.ARCHIVE_DELETE
    assert log.result is AuditResult.SUCCESS
    assert log.detail == {
        "archive_id": env.archive.id,
        "original_filename": "contract.pdf",
        "storage_cleanup_failed": False,
    }
    assert env.session.commits == 1


async def test_delete_archive_allowed_in_pending_correction() -> None:
    env = await _make_env(status=ArchiveStatus.PENDING_CORRECTION)

    result = await archive_service.delete_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        archive_repo=env.archives,
        status_log_repo=env.logs,
        audit_repo=env.audit,
        storage=env.storage,
    )

    assert result is False
    assert await env.archives.get_by_id(env.archive.id) is None
    assert env.storage.objects == {}


@pytest.mark.parametrize(
    ("status", "archived_at"),
    [
        (ArchiveStatus.ARCHIVED, BASE_TIME),
        (ArchiveStatus.VOIDED, None),
    ],
)
async def test_delete_archive_rejected_for_non_deletable_status(
    status: ArchiveStatus, archived_at: datetime | None
) -> None:
    env = await _make_env(status=status, archived_at=archived_at)

    with pytest.raises(DomainError) as exc_info:
        await archive_service.delete_archive(
            env.session,  # type: ignore[arg-type]
            archive_id=env.archive.id,
            actor=_actor(),
            archive_repo=env.archives,
            status_log_repo=env.logs,
            audit_repo=env.audit,
            storage=env.storage,
        )

    assert exc_info.value.code == ErrorCode.ARCHIVE_NOT_DELETABLE
    assert exc_info.value.http_status == 409
    assert await env.archives.get_by_id(env.archive.id) is not None
    assert "contracts/2026/01/original" in env.storage.objects
    assert env.audit.records == []
    assert env.session.commits == 0


async def test_delete_archive_missing_raises_not_found() -> None:
    env = await _make_env()

    with pytest.raises(DomainError) as exc_info:
        await archive_service.delete_archive(
            env.session,  # type: ignore[arg-type]
            archive_id=999999,
            actor=_actor(),
            archive_repo=env.archives,
            status_log_repo=env.logs,
            audit_repo=env.audit,
            storage=env.storage,
        )

    assert exc_info.value.code == ErrorCode.NOT_FOUND
    assert env.session.commits == 0


async def test_delete_archive_storage_cleanup_failure_marks_audit() -> None:
    env = await _make_env(preview_object_key="previews/c.pdf")
    env.storage.fail_remove = True

    result = await archive_service.delete_archive(
        env.session,  # type: ignore[arg-type]
        archive_id=env.archive.id,
        actor=_actor(),
        archive_repo=env.archives,
        status_log_repo=env.logs,
        audit_repo=env.audit,
        storage=env.storage,
    )

    assert result is True
    # DB 删除与审计已提交，不因对象删除失败回滚
    assert await env.archives.get_by_id(env.archive.id) is None
    assert len(env.storage.objects) == 2
    assert set(env.storage.removed_keys) == {
        "contracts/2026/01/original",
        "previews/c.pdf",
    }
    log = env.audit.records[-1]
    assert log.action is AuditAction.ARCHIVE_DELETE
    assert log.detail == {
        "archive_id": env.archive.id,
        "original_filename": "contract.pdf",
        "storage_cleanup_failed": True,
    }
    assert env.session.commits == 2  # 删除提交 + 更新审计标记


async def test_get_detail_returns_nested_data_and_operator_names() -> None:
    env = await _make_env()
    await env.logs.create(
        archive_id=env.archive.id,
        from_status=ArchiveStatus.PENDING_ARCHIVE,
        to_status=ArchiveStatus.ARCHIVED,
        action=StatusAction.ARCHIVE,
        reason=None,
        operator_id=env.reviewer_id,
        created_at=BASE_TIME + timedelta(hours=1),
    )

    detail = await archive_service.get_detail(
        archive_id=env.archive.id,
        archive_repo=env.archives,
        policy_repo=env.policies,
        product_repo=env.products,
        customer_repo=env.customers,
        status_log_repo=env.logs,
        user_repo=env.users,
    )

    assert detail.archive.id == env.archive.id
    assert detail.policy.policy_number == "P-0001"
    assert detail.product.name == "定期寿险"
    assert detail.policyholder.name == "张三"
    assert detail.insured.name == "李四"
    assert detail.registered_by_name == "操作员"
    assert len(detail.status_logs) == 2
    newest, oldest = detail.status_logs
    assert newest.log.action is StatusAction.ARCHIVE
    assert newest.operator_name == "审核员"
    assert oldest.log.action is StatusAction.REGISTER
    assert oldest.operator_name == "操作员"


async def test_get_detail_errors() -> None:
    env = await _make_env(with_policy=False)

    with pytest.raises(DomainError) as missing:
        await archive_service.get_detail(
            archive_id=999999,
            archive_repo=env.archives,
            policy_repo=env.policies,
            product_repo=env.products,
            customer_repo=env.customers,
            status_log_repo=env.logs,
            user_repo=env.users,
        )
    assert missing.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(InfrastructureError):
        await archive_service.get_detail(
            archive_id=env.archive.id,
            archive_repo=env.archives,
            policy_repo=env.policies,
            product_repo=env.products,
            customer_repo=env.customers,
            status_log_repo=env.logs,
            user_repo=env.users,
        )

"""演示数据纯生成器单元测试（不碰 DB/网络/对象存储）。"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.domain.demo_generator import (
    _CORRECTION_REASONS,
    _RETURN_PENDING_REASONS,
    _VOID_REASONS,
    DEMO_USERS,
    DemoDataset,
    DemoSourceData,
    generate_demo_dataset,
    id_card_check_digit,
    uscc_check_digit,
)
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    FileCategory,
    IdType,
    StatusAction,
    UserStatus,
)
from app.domain.identity import mask_id_number, validate_id_number
from app.domain.status_machine import requires_reason, transition

_DATA_DIR = Path(__file__).resolve().parents[2] / "app" / "demo_data"
_NOW = datetime(2026, 12, 17, 4, 0, tzinfo=UTC)
_NOW_NAIVE = _NOW.astimezone(UTC).replace(tzinfo=None)
_HEX32 = re.compile(r"^[0-9a-f]{32}$")
_ALLOWED_OPERATORS = {u.username for u in DEMO_USERS if u.status is UserStatus.ACTIVE} | {
    "admin"
}
_ACTIVE_BUSINESS = {
    u.username
    for u in DEMO_USERS
    if u.status is UserStatus.ACTIVE
    and u.username
    in {"wangfang", "liqiang", "zhangmin", "liuyang", "chenjing", "zhaolei"}
}


def _load_sources() -> DemoSourceData:
    return DemoSourceData(
        person_names=tuple(
            line.strip()
            for line in (_DATA_DIR / "person_names.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ),
        company_names=tuple(
            line.strip()
            for line in (_DATA_DIR / "company_names.txt")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        ),
        area_codes=tuple(
            line.strip()
            for line in (_DATA_DIR / "area_codes.txt").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ),
    )


@pytest.fixture(scope="module")
def sources() -> DemoSourceData:
    return _load_sources()


@pytest.fixture(scope="module")
def dataset(sources: DemoSourceData) -> DemoDataset:
    return generate_demo_dataset(300, seed=20261217, now=_NOW, sources=sources)


def test_snapshot_files_are_clean(sources: DemoSourceData) -> None:
    assert len(sources.person_names) == 8000
    assert len(set(sources.person_names)) == 8000
    assert all(2 <= len(name) <= 4 for name in sources.person_names)
    assert len(sources.company_names) == 600
    assert len(set(sources.company_names)) == 600
    assert len(sources.area_codes) == 2978
    assert all(len(code) == 6 and code.isdigit() for code in sources.area_codes)


def test_deterministic_and_seed_sensitive(sources: DemoSourceData) -> None:
    first = generate_demo_dataset(120, seed=7, now=_NOW, sources=sources)
    second = generate_demo_dataset(120, seed=7, now=_NOW, sources=sources)
    other = generate_demo_dataset(120, seed=8, now=_NOW, sources=sources)

    assert first == second
    assert first.archives != other.archives


def test_invalid_arguments(sources: DemoSourceData) -> None:
    with pytest.raises(ValueError):
        generate_demo_dataset(0, seed=1, now=_NOW, sources=sources)
    with pytest.raises(ValueError):
        generate_demo_dataset(
            10,
            seed=1,
            now=_NOW,
            sources=DemoSourceData(person_names=(), company_names=(), area_codes=()),
        )


def test_scale_and_full_distribution_coverage(dataset: DemoDataset) -> None:
    assert len(dataset.archives) == 300
    assert len(dataset.policies) > 0
    assert len(dataset.customers) > 0
    assert len(dataset.audits) > 0

    assert {archive.status for archive in dataset.archives} == set(ArchiveStatus)
    assert {archive.category for archive in dataset.archives} == set(FileCategory)
    assert {archive.file_ext for archive in dataset.archives} == {
        "pdf",
        "ofd",
        "jpg",
        "jpeg",
        "png",
    }
    assert {policy.product_code for policy in dataset.policies} == {
        "MEDICAL",
        "CRITICAL_ILLNESS",
        "ACCIDENT",
        "TERM_LIFE",
        "AUTO",
        "WHOLE_LIFE",
        "ANNUITY",
        "PROPERTY",
        "HOME",
        "TRAVEL",
    }
    assert {customer.id_type for customer in dataset.customers} == set(IdType)
    assert {user.status for user in dataset.users} == set(UserStatus)
    assert any(customer.is_organization for customer in dataset.customers)
    assert any(not customer.is_organization for customer in dataset.customers)

    months = {
        ((archive.registered_at + timedelta(hours=8)).year,
         (archive.registered_at + timedelta(hours=8)).month)
        for archive in dataset.archives
    }
    assert len(months) == 24
    ordered = sorted(months)
    assert ordered[0] == (2025, 1)
    assert ordered[-1] == (2026, 12)
    for (year, month), (next_year, next_month) in zip(ordered, ordered[1:], strict=False):
        assert (next_year * 12 + next_month) - (year * 12 + month) == 1


def test_generated_ids_are_valid_unique_and_masked(dataset: DemoDataset) -> None:
    seen: set[tuple[IdType, str]] = set()
    for customer in dataset.customers:
        normalized = validate_id_number(customer.id_type, customer.id_number)
        assert normalized == customer.id_number
        assert customer.id_number_masked == mask_id_number(customer.id_number)
        assert (customer.id_type, customer.id_number) not in seen
        seen.add((customer.id_type, customer.id_number))
        if customer.id_type is IdType.ID_CARD:
            assert customer.id_number[-1] == id_card_check_digit(customer.id_number[:17])
        if customer.id_type is IdType.CREDIT_CODE:
            assert customer.id_number.startswith("91")
            assert customer.id_number[-1] == uscc_check_digit(customer.id_number[:17])
        if not customer.is_organization:
            assert customer.id_type is not IdType.CREDIT_CODE
        if customer.phone is not None:
            assert re.fullmatch(r"[0-9+\-]{6,20}", customer.phone)


def test_checksum_algorithm_matches_known_public_examples() -> None:
    # 公开标准示例：身份证号 ISO 7064 MOD 11-2、统一社会信用代码 GB 32100
    assert id_card_check_digit("11010519491231002") == "X"
    assert uscc_check_digit("91350100M000100Y4") == "3"


def test_policy_archive_relations_and_time_ordering(dataset: DemoDataset) -> None:
    customers = {customer.ref: customer for customer in dataset.customers}
    customer_refs = set(customers)
    policies = {policy.ref: policy for policy in dataset.policies}
    policy_numbers = [policy.policy_number for policy in dataset.policies]
    assert len(policy_numbers) == len(set(policy_numbers))
    assert all(policy.policyholder_ref in customer_refs for policy in dataset.policies)
    assert all(policy.insured_ref in customer_refs for policy in dataset.policies)
    for policy in dataset.policies:
        assert policy.expiry_date >= policy.effective_date
        assert policy.created_by_username in _ACTIVE_BUSINESS
        assert policy.created_at < _NOW_NAIVE
        assert customers[policy.policyholder_ref].created_at <= policy.created_at
        assert customers[policy.insured_ref].created_at <= policy.created_at

    earliest_registered: dict[str, datetime] = {}
    for archive in dataset.archives:
        assert archive.policy_ref in policies
        assert archive.original_filename.endswith(f".{archive.file_ext}")
        assert archive.registered_by_username in _ACTIVE_BUSINESS
        earliest_registered[archive.policy_ref] = min(
            earliest_registered.get(archive.policy_ref, archive.registered_at),
            archive.registered_at,
        )
    for policy_ref, earliest in earliest_registered.items():
        assert policies[policy_ref].created_at < earliest
    assert set(earliest_registered) == set(policies)


def test_status_timelines_are_legal_and_complete(dataset: DemoDataset) -> None:
    seen_actions: set[StatusAction] = set()
    for archive in dataset.archives:
        logs = archive.status_logs
        assert logs, "档案至少应有一条登记流转记录"
        first = logs[0]
        assert first.from_status is None
        assert first.to_status is ArchiveStatus.PENDING_ARCHIVE
        assert first.action is StatusAction.REGISTER
        assert first.reason is None
        assert first.operator_username == archive.registered_by_username
        assert first.created_at == archive.registered_at

        current = ArchiveStatus.PENDING_ARCHIVE
        previous_time = first.created_at
        for log in logs[1:]:
            assert log.created_at > previous_time
            assert log.created_at <= _NOW_NAIVE
            previous_time = log.created_at
            assert log.from_status is current
            assert transition(current, log.action) is log.to_status
            if requires_reason(log.action):
                assert log.reason is not None and log.reason.strip()
                assert log.reason in (
                    *_CORRECTION_REASONS,
                    *_RETURN_PENDING_REASONS,
                    *_VOID_REASONS,
                )
            else:
                assert log.reason is None
            assert log.operator_username in _ALLOWED_OPERATORS
            current = log.to_status
            seen_actions.add(log.action)
        seen_actions.add(first.action)
        assert current is archive.status
        assert archive.registered_at <= _NOW_NAIVE
        assert archive.updated_at == logs[-1].created_at
        assert archive.updated_at <= _NOW_NAIVE
        archive_actions = [
            log.created_at for log in logs if log.to_status is ArchiveStatus.ARCHIVED
        ]
        if archive.status is ArchiveStatus.ARCHIVED:
            assert archive.archived_at == archive_actions[-1]
            assert archive.archived_at is not None
            assert archive.archived_at >= archive.registered_at
        else:
            assert archive.archived_at is None
    assert seen_actions == set(StatusAction)


def test_audit_logs_cover_all_actions_with_valid_refs(dataset: DemoDataset) -> None:
    policies = {policy.ref for policy in dataset.policies}
    archives = {archive.ref: archive for archive in dataset.archives}
    usernames = {u.username for u in DEMO_USERS} | {"admin"}
    action_counts: dict[AuditAction, int] = {}
    request_ids: set[str] = set()
    earliest = min(policy.created_at for policy in dataset.policies)

    for entry in dataset.audits:
        action_counts[entry.action] = action_counts.get(entry.action, 0) + 1
        assert earliest <= entry.created_at <= _NOW_NAIVE
        assert _HEX32.match(entry.request_id)
        assert entry.request_id not in request_ids
        request_ids.add(entry.request_id)
        assert entry.username is None or entry.username in usernames
        if entry.action is AuditAction.POLICY_REGISTER:
            assert entry.resource_ref in policies
            assert entry.result.value == "success"
            assert entry.detail is not None
            assert entry.detail["product_code"]
        elif entry.action is AuditAction.ARCHIVE_UPLOAD:
            assert entry.resource_ref in archives
            assert entry.detail is not None
            assert entry.detail["archive_ref"] == entry.resource_ref
            assert entry.detail["policy_ref"] in policies
        elif entry.action is AuditAction.ARCHIVE_STATUS:
            assert entry.resource_ref in archives
            assert entry.detail is not None
            assert set(entry.detail) == {"from", "to", "action"}
        elif entry.action is AuditAction.ARCHIVE_UPDATE:
            assert entry.resource_ref in archives
            assert entry.detail == {"changed": ["remark"]}
            archive = archives[entry.resource_ref]
            assert archive.registered_at <= entry.created_at <= archive.updated_at
        elif entry.action in (AuditAction.FILE_PREVIEW, AuditAction.FILE_DOWNLOAD):
            assert entry.resource_ref in archives
            assert entry.detail is not None
            assert entry.detail["archive_ref"] == entry.resource_ref
            assert entry.created_at >= archives[entry.resource_ref].registered_at
        elif entry.action is AuditAction.LOGIN_SUCCESS:
            assert entry.resource_ref in usernames
            assert entry.detail is None
        elif entry.action is AuditAction.LOGIN_FAILURE:
            assert entry.result.value == "failure"
            assert entry.resource_ref in usernames
            assert entry.detail == {"reason": "AUTH_INVALID_CREDENTIALS"}
        elif entry.action is AuditAction.STATS_EXPORT:
            assert entry.resource_ref is None
        assert re.fullmatch(r"10\.\d{1,3}\.\d{1,3}\.\d{1,3}", entry.ip_address)

    assert set(action_counts) == {
        AuditAction.POLICY_REGISTER,
        AuditAction.ARCHIVE_UPLOAD,
        AuditAction.ARCHIVE_STATUS,
        AuditAction.ARCHIVE_UPDATE,
        AuditAction.FILE_PREVIEW,
        AuditAction.FILE_DOWNLOAD,
        AuditAction.LOGIN_SUCCESS,
        AuditAction.LOGIN_FAILURE,
        AuditAction.STATS_EXPORT,
    }
    assert action_counts[AuditAction.POLICY_REGISTER] == len(dataset.policies)
    assert action_counts[AuditAction.ARCHIVE_UPLOAD] == len(dataset.archives)
    non_register_logs = sum(len(archive.status_logs) - 1 for archive in dataset.archives)
    assert action_counts[AuditAction.ARCHIVE_STATUS] == non_register_logs
    assert action_counts[AuditAction.ARCHIVE_UPDATE] > 0
    assert action_counts[AuditAction.FILE_PREVIEW] == 30
    assert action_counts[AuditAction.FILE_DOWNLOAD] == 15
    assert action_counts[AuditAction.STATS_EXPORT] == 2
    assert action_counts[AuditAction.LOGIN_FAILURE] == 2
    assert action_counts[AuditAction.LOGIN_SUCCESS] == 30


def test_small_target_below_month_window_still_works(sources: DemoSourceData) -> None:
    small = generate_demo_dataset(10, seed=3, now=_NOW, sources=sources)
    assert len(small.archives) == 10
    assert len(small.policies) >= 1
    assert len(small.audits) > 0


def test_month_boundary_early_morning_never_generates_future_or_reversed_times(
    sources: DemoSourceData,
) -> None:
    # 本地时间 2026-12-01 00:02（UTC 2026-11-30 16:02）：月初+凌晨边界
    boundary_now = datetime(2026, 11, 30, 16, 2, tzinfo=UTC)
    boundary_now_naive = boundary_now.astimezone(UTC).replace(tzinfo=None)
    ds = generate_demo_dataset(48, seed=99, now=boundary_now, sources=sources)
    for archive in ds.archives:
        assert archive.registered_at <= boundary_now_naive
        previous = archive.registered_at
        for status_log in archive.status_logs[1:]:
            assert status_log.created_at > previous
            assert status_log.created_at <= boundary_now_naive
            previous = status_log.created_at
        assert archive.updated_at <= boundary_now_naive
    for entry in ds.audits:
        assert entry.created_at <= boundary_now_naive

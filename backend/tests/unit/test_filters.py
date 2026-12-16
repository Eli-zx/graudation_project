"""归档检索过滤条件解析单元测试（纯领域逻辑，无 IO）。"""

from __future__ import annotations

from datetime import datetime

import pytest

from app.domain.enums import ArchiveStatus
from app.domain.errors import DomainError, ErrorCode
from app.domain.filters import (
    ArchiveFilter,
    PolicyNumberMode,
    SortField,
    SortOrder,
    parse_archive_filter,
)


def test_defaults() -> None:
    archive_filter = parse_archive_filter()

    assert archive_filter == ArchiveFilter()
    assert archive_filter.policy_number_mode is PolicyNumberMode.EXACT
    assert archive_filter.sort_by is SortField.REGISTERED_AT
    assert archive_filter.sort_order is SortOrder.DESC
    assert archive_filter.statuses == ()


def test_keywords_trimmed_and_blank_becomes_none() -> None:
    archive_filter = parse_archive_filter(
        policy_number="  P-0001  ",
        contract_name="  主合同  ",
        policyholder_name="   ",
        insured_name="",
        id_number=" 3601 0219 9001 0112 34 ",
    )

    assert archive_filter.policy_number == "P-0001"
    assert archive_filter.contract_name == "主合同"
    assert archive_filter.policyholder_name is None
    assert archive_filter.insured_name is None
    assert archive_filter.id_number == "360102199001011234"


def test_status_comma_separated_dedupes_and_ignores_blanks() -> None:
    assert parse_archive_filter(status="pending_archive").statuses == (
        ArchiveStatus.PENDING_ARCHIVE,
    )
    assert parse_archive_filter(
        status=" pending_correction , archived ,, pending_correction "
    ).statuses == (ArchiveStatus.PENDING_CORRECTION, ArchiveStatus.ARCHIVED)
    assert parse_archive_filter(status=" , ").statuses == ()


def test_invalid_status_rejected() -> None:
    with pytest.raises(DomainError) as exc_info:
        parse_archive_filter(status="archived,done")

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.http_status == 400
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "status"
    assert "done" in exc_info.value.errors[0]["message"]


def test_date_only_boundaries() -> None:
    archive_filter = parse_archive_filter(
        registered_from="2026-02-01",
        registered_to="2026-02-28",
        archived_from="2026-03-01",
        archived_to="2026-03-31",
    )

    assert archive_filter.registered_from == datetime(2026, 2, 1, 0, 0, 0)
    assert archive_filter.registered_to == datetime(2026, 2, 28, 23, 59, 59)
    assert archive_filter.archived_from == datetime(2026, 3, 1, 0, 0, 0)
    assert archive_filter.archived_to == datetime(2026, 3, 31, 23, 59, 59)


def test_iso_datetime_and_timezone_converted_to_naive_utc() -> None:
    archive_filter = parse_archive_filter(
        registered_from="2026-02-01T08:30:00Z",
        registered_to="2026-02-15T12:00:00",
        archived_from="2026-03-01T16:00:00+08:00",
        archived_to="2026-03-02T00:30:00.500000+08:00",
    )

    assert archive_filter.registered_from == datetime(2026, 2, 1, 8, 30, 0)
    assert archive_filter.registered_to == datetime(2026, 2, 15, 12, 0, 0)
    assert archive_filter.archived_from == datetime(2026, 3, 1, 8, 0, 0)
    assert archive_filter.archived_to == datetime(2026, 3, 1, 16, 30, 0, 500000)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("registered_from", "not-a-date"),
        ("registered_to", "2026-13-40"),
        ("archived_from", "2026/03/01"),
        ("archived_to", "2026-03-01T25:00:00"),
    ],
)
def test_invalid_datetime_rejected(field: str, value: str) -> None:
    with pytest.raises(DomainError) as exc_info:
        parse_archive_filter(**{field: value})

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == field


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"policy_number_mode": "regex"}, "policy_number_mode"),
        ({"sort_by": "contract_name"}, "sort_by"),
        ({"sort_order": "up"}, "sort_order"),
    ],
)
def test_invalid_enum_params_rejected(kwargs: dict[str, str], field: str) -> None:
    with pytest.raises(DomainError) as exc_info:
        parse_archive_filter(**kwargs)

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == field


def test_valid_enum_params() -> None:
    archive_filter = parse_archive_filter(
        policy_number_mode="fuzzy",
        sort_by="archived_at",
        sort_order="asc",
    )

    assert archive_filter.policy_number_mode is PolicyNumberMode.FUZZY
    assert archive_filter.sort_by is SortField.ARCHIVED_AT
    assert archive_filter.sort_order is SortOrder.ASC


def test_filter_is_immutable() -> None:
    archive_filter = parse_archive_filter(policy_number="P-1")
    with pytest.raises(AttributeError):
        archive_filter.policy_number = "P-2"  # type: ignore[misc]

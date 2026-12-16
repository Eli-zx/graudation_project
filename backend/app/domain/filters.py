"""归档检索过滤条件（领域值对象）与查询参数解析规则（Spec 5.4 / 7.7）。

- 日期时间参数接受 ISO 8601 或 YYYY-MM-DD；纯日期作为边界时
  registered_from/archived_from 取当日 00:00:00、registered_to/archived_to 取 23:59:59（UTC）；
- status 支持逗号分隔多选，非法值或非法枚举/时间/排序参数一律 400 VALIDATION_ERROR。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import StrEnum

from app.domain.enums import ArchiveStatus
from app.domain.errors import DomainError, ErrorCode

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class PolicyNumberMode(StrEnum):
    EXACT = "exact"
    FUZZY = "fuzzy"


class SortField(StrEnum):
    REGISTERED_AT = "registered_at"
    ARCHIVED_AT = "archived_at"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


@dataclass(frozen=True, slots=True)
class ArchiveFilter:
    policy_number: str | None = None
    policy_number_mode: PolicyNumberMode = PolicyNumberMode.EXACT
    contract_name: str | None = None
    product_id: int | None = None
    policyholder_name: str | None = None
    insured_name: str | None = None
    id_number: str | None = None
    statuses: tuple[ArchiveStatus, ...] = ()
    registered_by: int | None = None
    registered_from: datetime | None = None
    registered_to: datetime | None = None
    archived_from: datetime | None = None
    archived_to: datetime | None = None
    sort_by: SortField = SortField.REGISTERED_AT
    sort_order: SortOrder = SortOrder.DESC


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _validation_error(field: str, message: str) -> DomainError:
    return DomainError(
        ErrorCode.VALIDATION_ERROR,
        message,
        errors=[{"field": field, "message": message}],
    )


def _parse_datetime(
    value: str | None, *, field: str, end_of_day: bool
) -> datetime | None:
    cleaned = _clean(value)
    if cleaned is None:
        return None
    if _DATE_ONLY.match(cleaned):
        try:
            parsed_date = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise _validation_error(field, "日期格式不正确") from exc
        if end_of_day:
            return datetime(
                parsed_date.year, parsed_date.month, parsed_date.day, 23, 59, 59
            )
        return datetime(parsed_date.year, parsed_date.month, parsed_date.day, 0, 0, 0)
    iso_value = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.fromisoformat(iso_value)
    except ValueError as exc:
        raise _validation_error(field, "时间格式不正确") from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def _parse_statuses(status: str | None) -> tuple[ArchiveStatus, ...]:
    cleaned = _clean(status)
    if cleaned is None:
        return ()
    statuses: list[ArchiveStatus] = []
    invalid: list[str] = []
    for part in cleaned.split(","):
        item = part.strip()
        if not item:
            continue
        try:
            value = ArchiveStatus(item)
        except ValueError:
            invalid.append(item)
            continue
        if value not in statuses:
            statuses.append(value)
    if invalid:
        raise _validation_error(
            "status", f"不支持的归档状态：{', '.join(invalid)}"
        )
    return tuple(statuses)


def parse_datetime_param(
    value: str | None, *, field: str, end_of_day: bool = False
) -> datetime | None:
    """公开的时间参数解析（供统计看板的 date_from/date_to 复用同一规则）。"""
    return _parse_datetime(value, field=field, end_of_day=end_of_day)


def _parse_enum[EnumT: StrEnum](
    enum_type: type[EnumT], value: str, field: str
) -> EnumT:
    try:
        return enum_type(value.strip())
    except ValueError as exc:
        allowed = "、".join(item.value for item in enum_type)
        raise _validation_error(field, f"{field} 只能为：{allowed}") from exc


def parse_archive_filter(
    *,
    policy_number: str | None = None,
    policy_number_mode: str = "exact",
    contract_name: str | None = None,
    product_id: int | None = None,
    policyholder_name: str | None = None,
    insured_name: str | None = None,
    id_number: str | None = None,
    status: str | None = None,
    registered_by: int | None = None,
    registered_from: str | None = None,
    registered_to: str | None = None,
    archived_from: str | None = None,
    archived_to: str | None = None,
    sort_by: str = "registered_at",
    sort_order: str = "desc",
) -> ArchiveFilter:
    cleaned_id_number = _clean(id_number)
    normalized_id_number = (
        "".join(cleaned_id_number.split()) if cleaned_id_number is not None else None
    )
    return ArchiveFilter(
        policy_number=_clean(policy_number),
        policy_number_mode=_parse_enum(
            PolicyNumberMode, policy_number_mode, "policy_number_mode"
        ),
        contract_name=_clean(contract_name),
        product_id=product_id,
        policyholder_name=_clean(policyholder_name),
        insured_name=_clean(insured_name),
        id_number=normalized_id_number,
        statuses=_parse_statuses(status),
        registered_by=registered_by,
        registered_from=_parse_datetime(
            registered_from, field="registered_from", end_of_day=False
        ),
        registered_to=_parse_datetime(
            registered_to, field="registered_to", end_of_day=True
        ),
        archived_from=_parse_datetime(
            archived_from, field="archived_from", end_of_day=False
        ),
        archived_to=_parse_datetime(archived_to, field="archived_to", end_of_day=True),
        sort_by=_parse_enum(SortField, sort_by, "sort_by"),
        sort_order=_parse_enum(SortOrder, sort_order, "sort_order"),
    )

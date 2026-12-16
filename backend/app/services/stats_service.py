"""统计看板与明细导出应用服务（Spec 7.7）。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import anyio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.core.security import IdNumberHasher
from app.domain.entities import ArchiveExportRow
from app.domain.enums import ArchiveStatus, AuditAction, AuditResourceType, AuditResult
from app.domain.errors import DomainError, ErrorCode
from app.domain.filters import ArchiveFilter
from app.domain.repositories import ArchiveRepository, AuditRepository
from app.infrastructure.db.base import utcnow
from app.infrastructure.export.excel import STATUS_LABELS, build_archives_workbook
from app.services.archive_query_service import build_id_number_hashes

MAX_EXPORT_ROWS = 10000

_MIN_MONTHS = 1
_MAX_MONTHS = 36


@dataclass(frozen=True, slots=True)
class StatusSlice:
    status: str
    label: str
    count: int


@dataclass(frozen=True, slots=True)
class ProductSlice:
    product_id: int
    product_name: str
    count: int


@dataclass(frozen=True, slots=True)
class MonthlyPoint:
    month: str
    registered: int
    archived: int


@dataclass(frozen=True, slots=True)
class RegistrarSlice:
    user_id: int
    real_name: str
    count: int


@dataclass(frozen=True, slots=True)
class DashboardData:
    by_status: tuple[StatusSlice, ...]
    by_product: tuple[ProductSlice, ...]
    monthly: tuple[MonthlyPoint, ...]
    by_registrar: tuple[RegistrarSlice, ...]


@dataclass(frozen=True, slots=True)
class ExportResult:
    filename: str
    content: bytes


def _month_start(year: int, month: int, offset: int) -> datetime:
    total = year * 12 + (month - 1) + offset
    new_year, new_month = divmod(total, 12)
    return datetime(new_year, new_month + 1, 1)


async def dashboard(
    *,
    archive_repo: ArchiveRepository,
    archive_filter: ArchiveFilter,
    months: int = 12,
) -> DashboardData:
    if not _MIN_MONTHS <= months <= _MAX_MONTHS:
        message = f"months 取值范围为 {_MIN_MONTHS}~{_MAX_MONTHS}"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "months", "message": message}],
        )

    status_counts = await archive_repo.count_by_status(archive_filter=archive_filter)
    by_status = tuple(
        StatusSlice(
            status=status.value,
            label=STATUS_LABELS[status],
            count=status_counts.get(status, 0),
        )
        for status in ArchiveStatus
    )

    by_product = tuple(
        ProductSlice(product_id=product_id, product_name=product_name, count=count)
        for product_id, product_name, count in await archive_repo.count_by_product(
            archive_filter=archive_filter
        )
    )

    now = utcnow()
    window_start = _month_start(now.year, now.month, -(months - 1))
    next_month_start = _month_start(now.year, now.month, 1)
    window_end = next_month_start - timedelta(seconds=1)
    registered_map = await archive_repo.count_registered_by_month(
        archive_filter=archive_filter, start=window_start, end=window_end
    )
    archived_map = await archive_repo.count_archived_by_month(
        archive_filter=archive_filter, start=window_start, end=window_end
    )
    monthly_points: list[MonthlyPoint] = []
    for offset in range(-(months - 1), 1):
        month_dt = _month_start(now.year, now.month, offset)
        key = f"{month_dt.year:04d}-{month_dt.month:02d}"
        monthly_points.append(
            MonthlyPoint(
                month=key,
                registered=registered_map.get(key, 0),
                archived=archived_map.get(key, 0),
            )
        )

    by_registrar = tuple(
        RegistrarSlice(user_id=user_id, real_name=real_name, count=count)
        for user_id, real_name, count in await archive_repo.count_by_registrar(
            archive_filter=archive_filter
        )
    )

    return DashboardData(
        by_status=by_status,
        by_product=by_product,
        monthly=tuple(monthly_points),
        by_registrar=by_registrar,
    )


def _filter_summary(archive_filter: ArchiveFilter) -> dict[str, object]:
    """审计用过滤条件摘要：只记录筛选维度，不回显任何敏感输入值。"""
    return {
        "statuses": [status.value for status in archive_filter.statuses],
        "product_id": archive_filter.product_id,
        "registered_by": archive_filter.registered_by,
        "has_policy_number_filter": archive_filter.policy_number is not None,
        "has_keyword_filter": bool(
            archive_filter.policy_number
            or archive_filter.contract_name
            or archive_filter.policyholder_name
            or archive_filter.insured_name
        ),
        "has_id_number_filter": archive_filter.id_number is not None,
        "has_date_filter": any(
            value is not None
            for value in (
                archive_filter.registered_from,
                archive_filter.registered_to,
                archive_filter.archived_from,
                archive_filter.archived_to,
            )
        ),
    }


async def export_archives(
    session: AsyncSession,
    *,
    archive_filter: ArchiveFilter,
    actor: Actor,
    archive_repo: ArchiveRepository,
    hasher: IdNumberHasher,
    audit_repo: AuditRepository,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ExportResult:
    hashes = build_id_number_hashes(archive_filter.id_number, hasher)
    total = await archive_repo.count(
        archive_filter=archive_filter, id_number_hashes=hashes
    )
    if total > MAX_EXPORT_ROWS:
        raise DomainError(ErrorCode.EXPORT_TOO_LARGE)

    rows: list[ArchiveExportRow] = await archive_repo.list_for_export(
        archive_filter=archive_filter,
        id_number_hashes=hashes,
        limit=MAX_EXPORT_ROWS,
    )
    buffer = await anyio.to_thread.run_sync(build_archives_workbook, rows)
    content = buffer.getvalue()

    filename = f"合同档案明细_{(utcnow() + timedelta(hours=8)).strftime('%Y%m%d%H%M%S')}.xlsx"
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.STATS_EXPORT,
        resource_type=AuditResourceType.ARCHIVE,
        resource_id=None,
        result=AuditResult.SUCCESS,
        detail={"row_count": len(rows), "filters": _filter_summary(archive_filter)},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return ExportResult(filename=filename, content=content)

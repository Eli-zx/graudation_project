"""统计看板与明细导出接口。"""

from __future__ import annotations

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.deps import Actor, AppSettings, DbSession, require_permission
from app.core.security import IdNumberHasher
from app.domain.enums import PermissionCode
from app.domain.filters import ArchiveFilter, parse_archive_filter, parse_datetime_param
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.schemas.common import ok
from app.schemas.stats import (
    DashboardOut,
    MonthlyPointOut,
    ProductSliceOut,
    RegistrarSliceOut,
    StatusSliceOut,
)
from app.services import stats_service

router = APIRouter(prefix="/stats", tags=["stats"])

StatsViewActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.STATS_VIEW.value))
]
StatsExportActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.STATS_EXPORT.value))
]

_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


@router.get("/dashboard")
async def get_dashboard(
    actor: StatsViewActor,
    session: DbSession,
    date_from: Annotated[str | None, Query()] = None,
    date_to: Annotated[str | None, Query()] = None,
    product_id: Annotated[int | None, Query()] = None,
    months: Annotated[int, Query(ge=1, le=36)] = 12,
) -> dict[str, object]:
    archive_filter = ArchiveFilter(
        product_id=product_id,
        registered_from=parse_datetime_param(
            date_from, field="date_from", end_of_day=False
        ),
        registered_to=parse_datetime_param(date_to, field="date_to", end_of_day=True),
    )
    data = await stats_service.dashboard(
        archive_repo=SqlAlchemyArchiveRepository(session),
        archive_filter=archive_filter,
        months=months,
    )
    out = DashboardOut(
        by_status=[
            StatusSliceOut(status=item.status, label=item.label, count=item.count)
            for item in data.by_status
        ],
        by_product=[
            ProductSliceOut(
                product_id=item.product_id,
                product_name=item.product_name,
                count=item.count,
            )
            for item in data.by_product
        ],
        monthly=[
            MonthlyPointOut(
                month=item.month, registered=item.registered, archived=item.archived
            )
            for item in data.monthly
        ],
        by_registrar=[
            RegistrarSliceOut(
                user_id=item.user_id, real_name=item.real_name, count=item.count
            )
            for item in data.by_registrar
        ],
    )
    return ok(out.model_dump())


@router.get("/archives/export")
async def export_archives(
    actor: StatsExportActor,
    session: DbSession,
    settings: AppSettings,
    request: Request,
    policy_number: Annotated[str | None, Query(max_length=50)] = None,
    policy_number_mode: Annotated[str, Query()] = "exact",
    contract_name: Annotated[str | None, Query(max_length=200)] = None,
    product_id: Annotated[int | None, Query()] = None,
    policyholder_name: Annotated[str | None, Query(max_length=100)] = None,
    insured_name: Annotated[str | None, Query(max_length=100)] = None,
    id_number: Annotated[str | None, Query(max_length=64)] = None,
    status: Annotated[str | None, Query(max_length=200)] = None,
    registered_by: Annotated[int | None, Query()] = None,
    registered_from: Annotated[str | None, Query()] = None,
    registered_to: Annotated[str | None, Query()] = None,
    archived_from: Annotated[str | None, Query()] = None,
    archived_to: Annotated[str | None, Query()] = None,
) -> Response:
    archive_filter = parse_archive_filter(
        policy_number=policy_number,
        policy_number_mode=policy_number_mode,
        contract_name=contract_name,
        product_id=product_id,
        policyholder_name=policyholder_name,
        insured_name=insured_name,
        id_number=id_number,
        status=status,
        registered_by=registered_by,
        registered_from=registered_from,
        registered_to=registered_to,
        archived_from=archived_from,
        archived_to=archived_to,
    )
    result = await stats_service.export_archives(
        session,
        archive_filter=archive_filter,
        actor=actor,
        archive_repo=SqlAlchemyArchiveRepository(session),
        hasher=IdNumberHasher(settings.id_hash_secret),
        audit_repo=SqlAlchemyAuditRepository(session),
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    encoded_filename = quote(result.filename, safe="")
    headers = {
        "Content-Disposition": (
            f"attachment; filename=\"archives.xlsx\"; filename*=UTF-8''{encoded_filename}"
        ),
        "X-Content-Type-Options": "nosniff",
    }
    return Response(
        content=result.content,
        media_type=_XLSX_MEDIA_TYPE,
        headers=headers,
    )

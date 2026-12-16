"""审计日志查询接口（只读，需 audit:view 权限点）。"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import Actor, DbSession, require_permission
from app.domain.enums import AuditAction, AuditResourceType, AuditResult, PermissionCode
from app.domain.errors import DomainError, ErrorCode
from app.domain.filters import parse_datetime_param
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.schemas.audit import AuditLogListOut, AuditLogOut
from app.schemas.common import iso_utc, ok
from app.services import audit_service

router = APIRouter(prefix="/audit-logs", tags=["audit"])

AuditViewActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.AUDIT_VIEW.value))
]


def _parse_optional_enum[EnumT: StrEnum](
    enum_type: type[EnumT], value: str | None, field: str
) -> EnumT | None:
    if value is None or not value.strip():
        return None
    try:
        return enum_type(value.strip())
    except ValueError as exc:
        allowed = "、".join(item.value for item in enum_type)
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            f"{field} 不合法",
            errors=[{"field": field, "message": f"{field} 只能为：{allowed}"}],
        ) from exc


@router.get("")
async def list_audit_logs(
    actor: AuditViewActor,
    session: DbSession,
    username: Annotated[str | None, Query(max_length=50)] = None,
    action: Annotated[str | None, Query(max_length=50)] = None,
    resource_type: Annotated[str | None, Query(max_length=50)] = None,
    result: Annotated[str | None, Query(max_length=20)] = None,
    date_from: Annotated[str | None, Query()] = None,
    date_to: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, object]:
    page_data = await audit_service.list_logs(
        audit_repo=SqlAlchemyAuditRepository(session),
        page=page,
        page_size=page_size,
        username=username,
        action=_parse_optional_enum(AuditAction, action, "action"),
        resource_type=_parse_optional_enum(
            AuditResourceType, resource_type, "resource_type"
        ),
        result=_parse_optional_enum(AuditResult, result, "result"),
        date_from=parse_datetime_param(
            date_from, field="date_from", end_of_day=False
        ),
        date_to=parse_datetime_param(date_to, field="date_to", end_of_day=True),
    )
    out = AuditLogListOut(
        items=[
            AuditLogOut(
                id=log.id,
                user_id=log.user_id,
                username=log.username,
                action=log.action.value,
                resource_type=log.resource_type.value,
                resource_id=log.resource_id,
                result=log.result.value,
                detail=log.detail,
                ip_address=log.ip_address,
                request_id=log.request_id,
                created_at=iso_utc(log.created_at),
            )
            for log in page_data.items
        ],
        total=page_data.total,
        page=page_data.page,
        page_size=page_data.page_size,
    )
    return ok(out.model_dump())

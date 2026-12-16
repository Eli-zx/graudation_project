"""审计日志查询应用服务。"""

from __future__ import annotations

from datetime import datetime

from app.domain.entities import AuditLog, Page
from app.domain.enums import AuditAction, AuditResourceType, AuditResult
from app.domain.repositories import AuditRepository


async def list_logs(
    *,
    audit_repo: AuditRepository,
    page: int,
    page_size: int,
    username: str | None = None,
    action: AuditAction | None = None,
    resource_type: AuditResourceType | None = None,
    result: AuditResult | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Page[AuditLog]:
    cleaned_username = username.strip() if username is not None else None
    if not cleaned_username:
        cleaned_username = None
    return await audit_repo.list_paged(
        page=page,
        page_size=page_size,
        username=cleaned_username,
        action=action,
        resource_type=resource_type,
        result=result,
        date_from=date_from,
        date_to=date_to,
    )

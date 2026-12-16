"""审计日志仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import AuditLog, Page
from app.domain.enums import AuditAction, AuditResourceType, AuditResult
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import AuditLog as AuditLogModel

LIKE_ESCAPE = "\\"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_entity(row: AuditLogModel) -> AuditLog:
    return AuditLog(
        id=row.id,
        user_id=row.user_id,
        username=row.username,
        action=AuditAction(row.action),
        resource_type=AuditResourceType(row.resource_type),
        resource_id=row.resource_id,
        result=AuditResult(row.result),
        detail=row.detail,
        ip_address=row.ip_address,
        request_id=row.request_id,
        created_at=row.created_at,
    )


class SqlAlchemyAuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        *,
        user_id: int | None,
        username: str | None,
        action: AuditAction,
        resource_type: AuditResourceType,
        resource_id: str | None,
        result: AuditResult,
        detail: dict[str, Any] | None,
        ip_address: str | None,
        request_id: str | None,
        created_at: datetime | None = None,
    ) -> AuditLog:
        row = AuditLogModel(
            user_id=user_id,
            username=username,
            action=action.value,
            resource_type=resource_type.value,
            resource_id=resource_id,
            result=result.value,
            detail=detail,
            ip_address=ip_address,
            request_id=request_id,
            created_at=created_at or utcnow(),
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def update_detail(self, audit_id: int, detail: dict[str, Any]) -> None:
        row = await self._session.get(AuditLogModel, audit_id)
        if row is None:
            raise DomainError(ErrorCode.NOT_FOUND, "审计记录不存在")
        row.detail = detail
        await self._session.flush()

    async def list_paged(
        self,
        *,
        page: int,
        page_size: int,
        username: str | None = None,
        action: AuditAction | None = None,
        resource_type: AuditResourceType | None = None,
        result: AuditResult | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> Page[AuditLog]:
        conditions: list[ColumnElement[bool]] = []
        if username:
            pattern = f"%{_escape_like(username)}%"
            conditions.append(AuditLogModel.username.like(pattern, escape=LIKE_ESCAPE))
        if action is not None:
            conditions.append(AuditLogModel.action == action.value)
        if resource_type is not None:
            conditions.append(AuditLogModel.resource_type == resource_type.value)
        if result is not None:
            conditions.append(AuditLogModel.result == result.value)
        if date_from is not None:
            conditions.append(AuditLogModel.created_at >= date_from)
        if date_to is not None:
            conditions.append(AuditLogModel.created_at <= date_to)

        total = int(
            await self._session.scalar(
                select(func.count()).select_from(AuditLogModel).where(*conditions)
            )
            or 0
        )
        rows = (
            await self._session.scalars(
                select(AuditLogModel)
                .where(*conditions)
                .order_by(AuditLogModel.created_at.desc(), AuditLogModel.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        ).all()
        return Page(
            items=tuple(_to_entity(row) for row in rows),
            total=total,
            page=page,
            page_size=page_size,
        )

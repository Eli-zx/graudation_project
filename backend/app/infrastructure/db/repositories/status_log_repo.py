"""档案状态流转记录仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import StatusLog
from app.domain.enums import ArchiveStatus, StatusAction
from app.infrastructure.db.models import ArchiveStatusLog as StatusLogModel


def _to_entity(row: StatusLogModel) -> StatusLog:
    return StatusLog(
        id=row.id,
        archive_id=row.archive_id,
        from_status=ArchiveStatus(row.from_status) if row.from_status else None,
        to_status=ArchiveStatus(row.to_status),
        action=StatusAction(row.action),
        reason=row.reason,
        operator_id=row.operator_id,
        created_at=row.created_at,
    )


class SqlAlchemyStatusLogRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        archive_id: int,
        from_status: ArchiveStatus | None,
        to_status: ArchiveStatus,
        action: StatusAction,
        reason: str | None,
        operator_id: int,
        created_at: datetime,
    ) -> StatusLog:
        row = StatusLogModel(
            archive_id=archive_id,
            from_status=from_status.value if from_status is not None else None,
            to_status=to_status.value,
            action=action.value,
            reason=reason,
            operator_id=operator_id,
            created_at=created_at,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def list_by_archive(self, archive_id: int) -> list[StatusLog]:
        """按操作时间倒序（最新在前），同一秒按 id 倒序。"""
        rows = (
            await self._session.scalars(
                select(StatusLogModel)
                .where(StatusLogModel.archive_id == archive_id)
                .order_by(StatusLogModel.created_at.desc(), StatusLogModel.id.desc())
            )
        ).all()
        return [_to_entity(row) for row in rows]

    async def delete_by_archive(self, archive_id: int) -> None:
        await self._session.execute(
            delete(StatusLogModel).where(StatusLogModel.archive_id == archive_id)
        )

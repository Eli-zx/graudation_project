"""合同档案仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import ContractArchive
from app.domain.enums import ArchiveStatus, FileCategory
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import ContractArchive as ArchiveModel


def _to_entity(row: ArchiveModel) -> ContractArchive:
    return ContractArchive(
        id=row.id,
        policy_id=row.policy_id,
        contract_name=row.contract_name,
        category=FileCategory(row.category),
        original_filename=row.original_filename,
        file_ext=row.file_ext,
        mime_type=row.mime_type,
        file_size=row.file_size,
        sha256=row.sha256,
        object_key=row.object_key,
        preview_object_key=row.preview_object_key,
        status=ArchiveStatus(row.status),
        registered_by=row.registered_by,
        registered_at=row.registered_at,
        archived_at=row.archived_at,
        remark=row.remark,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyArchiveRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, archive_id: int) -> ContractArchive | None:
        row = await self._session.get(ArchiveModel, archive_id)
        return _to_entity(row) if row is not None else None

    async def get_for_update(self, archive_id: int) -> ContractArchive | None:
        """SELECT ... FOR UPDATE 行锁：状态流转在事务内串行化并发修改。"""
        row = (
            await self._session.execute(
                select(ArchiveModel).where(ArchiveModel.id == archive_id).with_for_update()
            )
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def list_by_policy(self, policy_id: int) -> list[ContractArchive]:
        rows = (
            await self._session.scalars(
                select(ArchiveModel)
                .where(ArchiveModel.policy_id == policy_id)
                .order_by(ArchiveModel.registered_at.desc(), ArchiveModel.id.desc())
            )
        ).all()
        return [_to_entity(row) for row in rows]

    async def create(
        self,
        *,
        policy_id: int,
        contract_name: str,
        category: FileCategory,
        original_filename: str,
        file_ext: str,
        mime_type: str,
        file_size: int,
        sha256: str,
        object_key: str,
        status: ArchiveStatus = ArchiveStatus.PENDING_ARCHIVE,
        registered_by: int,
        registered_at: datetime,
        remark: str | None,
    ) -> ContractArchive:
        now = utcnow()
        row = ArchiveModel(
            policy_id=policy_id,
            contract_name=contract_name,
            category=category.value,
            original_filename=original_filename,
            file_ext=file_ext,
            mime_type=mime_type,
            file_size=file_size,
            sha256=sha256,
            object_key=object_key,
            preview_object_key=None,
            status=status.value,
            registered_by=registered_by,
            registered_at=registered_at,
            archived_at=None,
            remark=remark,
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def update(self, archive: ContractArchive) -> ContractArchive:
        row = await self._session.get(ArchiveModel, archive.id)
        if row is None:
            raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")
        row.contract_name = archive.contract_name
        row.category = archive.category.value
        row.preview_object_key = archive.preview_object_key
        row.status = archive.status.value
        row.archived_at = archive.archived_at
        row.remark = archive.remark
        row.updated_at = utcnow()
        await self._session.flush()
        return _to_entity(row)

    async def delete(self, archive_id: int) -> None:
        await self._session.execute(
            delete(ArchiveModel).where(ArchiveModel.id == archive_id)
        )

    async def exists_archived_for_policy(self, policy_id: int) -> bool:
        count = await self._session.scalar(
            select(func.count())
            .select_from(ArchiveModel)
            .where(
                ArchiveModel.policy_id == policy_id,
                ArchiveModel.status == ArchiveStatus.ARCHIVED.value,
            )
        )
        return bool(count)

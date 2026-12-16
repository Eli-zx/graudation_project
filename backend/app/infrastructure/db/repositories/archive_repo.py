"""合同档案仓储的 SQLAlchemy 异步实现（CRUD + 条件检索 + 登记人选项）。"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.domain.entities import ArchiveSearchRow, ContractArchive, Page
from app.domain.enums import ArchiveStatus, FileCategory
from app.domain.errors import DomainError, ErrorCode
from app.domain.filters import ArchiveFilter, PolicyNumberMode, SortField, SortOrder
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import ContractArchive as ArchiveModel
from app.infrastructure.db.models import Customer as CustomerModel
from app.infrastructure.db.models import InsuranceProduct as ProductModel
from app.infrastructure.db.models import Policy as PolicyModel
from app.infrastructure.db.models import User as UserModel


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


def _build_conditions(
    archive_filter: ArchiveFilter,
    id_number_hashes: Sequence[str],
    *,
    holder: object,
    insured: object,
) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = []
    if archive_filter.policy_number:
        if archive_filter.policy_number_mode is PolicyNumberMode.EXACT:
            conditions.append(PolicyModel.policy_number == archive_filter.policy_number)
        else:
            conditions.append(
                PolicyModel.policy_number.contains(
                    archive_filter.policy_number, autoescape=True
                )
            )
    if archive_filter.contract_name:
        conditions.append(
            ArchiveModel.contract_name.contains(
                archive_filter.contract_name, autoescape=True
            )
        )
    if archive_filter.product_id is not None:
        conditions.append(PolicyModel.product_id == archive_filter.product_id)
    if archive_filter.policyholder_name:
        conditions.append(
            holder.name.contains(archive_filter.policyholder_name, autoescape=True)  # type: ignore[attr-defined]
        )
    if archive_filter.insured_name:
        conditions.append(
            insured.name.contains(archive_filter.insured_name, autoescape=True)  # type: ignore[attr-defined]
        )
    if id_number_hashes:
        hashes = list(id_number_hashes)
        conditions.append(
            or_(
                holder.id_number_hash.in_(hashes),  # type: ignore[attr-defined]
                insured.id_number_hash.in_(hashes),  # type: ignore[attr-defined]
            )
        )
    if archive_filter.statuses:
        conditions.append(
            ArchiveModel.status.in_([status.value for status in archive_filter.statuses])
        )
    if archive_filter.registered_by is not None:
        conditions.append(ArchiveModel.registered_by == archive_filter.registered_by)
    if archive_filter.registered_from is not None:
        conditions.append(ArchiveModel.registered_at >= archive_filter.registered_from)
    if archive_filter.registered_to is not None:
        conditions.append(ArchiveModel.registered_at <= archive_filter.registered_to)
    if archive_filter.archived_from is not None:
        conditions.append(ArchiveModel.archived_at >= archive_filter.archived_from)
    if archive_filter.archived_to is not None:
        conditions.append(ArchiveModel.archived_at <= archive_filter.archived_to)
    return conditions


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

    async def count(
        self,
        *,
        archive_filter: ArchiveFilter,
        id_number_hashes: Sequence[str],
    ) -> int:
        holder = aliased(CustomerModel)
        insured = aliased(CustomerModel)
        conditions = _build_conditions(
            archive_filter, id_number_hashes, holder=holder, insured=insured
        )
        total = await self._session.scalar(
            select(func.count(ArchiveModel.id))
            .select_from(ArchiveModel)
            .join(PolicyModel, PolicyModel.id == ArchiveModel.policy_id)
            .join(ProductModel, ProductModel.id == PolicyModel.product_id)
            .join(holder, holder.id == PolicyModel.policyholder_id)
            .join(insured, insured.id == PolicyModel.insured_id)
            .where(*conditions)
        )
        return int(total or 0)

    async def search(
        self,
        *,
        archive_filter: ArchiveFilter,
        id_number_hashes: Sequence[str],
        page: int,
        page_size: int,
    ) -> Page[ArchiveSearchRow]:
        holder = aliased(CustomerModel)
        insured = aliased(CustomerModel)
        conditions = _build_conditions(
            archive_filter, id_number_hashes, holder=holder, insured=insured
        )

        total = await self.count(
            archive_filter=archive_filter, id_number_hashes=id_number_hashes
        )

        sort_column = (
            ArchiveModel.registered_at
            if archive_filter.sort_by is SortField.REGISTERED_AT
            else ArchiveModel.archived_at
        )
        primary_order = (
            sort_column.asc()
            if archive_filter.sort_order is SortOrder.ASC
            else sort_column.desc()
        )
        stmt = (
            select(
                ArchiveModel,
                PolicyModel.policy_number,
                ProductModel.name,
                holder.name,
                insured.name,
                UserModel.real_name,
            )
            .join(PolicyModel, PolicyModel.id == ArchiveModel.policy_id)
            .join(ProductModel, ProductModel.id == PolicyModel.product_id)
            .join(holder, holder.id == PolicyModel.policyholder_id)
            .join(insured, insured.id == PolicyModel.insured_id)
            .join(UserModel, UserModel.id == ArchiveModel.registered_by)
            .where(*conditions)
            .order_by(primary_order, ArchiveModel.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        rows = (await self._session.execute(stmt)).all()
        items = tuple(
            ArchiveSearchRow(
                archive=_to_entity(row[0]),
                policy_number=row[1],
                product_name=row[2],
                policyholder_name=row[3],
                insured_name=row[4],
                registered_by_name=row[5],
            )
            for row in rows
        )
        return Page(items=items, total=total, page=page, page_size=page_size)

    async def list_registrars(self) -> list[tuple[int, str]]:
        stmt = (
            select(UserModel.id, UserModel.real_name)
            .join(ArchiveModel, ArchiveModel.registered_by == UserModel.id)
            .group_by(UserModel.id, UserModel.real_name)
            .order_by(UserModel.id.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(int(user_id), str(real_name)) for user_id, real_name in rows]

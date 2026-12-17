"""保单仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import ColumnElement, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.domain.entities import Page, Policy, PolicyListRow
from app.domain.enums import ArchiveStatus
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import ContractArchive as ArchiveModel
from app.infrastructure.db.models import Customer as CustomerModel
from app.infrastructure.db.models import InsuranceProduct as ProductModel
from app.infrastructure.db.models import Policy as PolicyModel
from app.infrastructure.db.models import User as UserModel

_LIKE_ESCAPE = "\\"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_entity(row: PolicyModel) -> Policy:
    return Policy(
        id=row.id,
        policy_number=row.policy_number,
        product_id=row.product_id,
        policyholder_id=row.policyholder_id,
        insured_id=row.insured_id,
        effective_date=row.effective_date,
        expiry_date=row.expiry_date,
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyPolicyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, policy_id: int) -> Policy | None:
        row = await self._session.get(PolicyModel, policy_id)
        return _to_entity(row) if row is not None else None

    async def get_by_number(self, policy_number: str) -> Policy | None:
        row = (
            await self._session.execute(
                select(PolicyModel).where(PolicyModel.policy_number == policy_number)
            )
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def create(
        self,
        *,
        policy_number: str,
        product_id: int,
        policyholder_id: int,
        insured_id: int,
        effective_date: date,
        expiry_date: date,
        remark: str | None,
        created_by: int,
    ) -> Policy:
        now = utcnow()
        row = PolicyModel(
            policy_number=policy_number,
            product_id=product_id,
            policyholder_id=policyholder_id,
            insured_id=insured_id,
            effective_date=effective_date,
            expiry_date=expiry_date,
            remark=remark,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def update(self, policy: Policy) -> Policy:
        row = await self._session.get(PolicyModel, policy.id)
        if row is None:
            raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")
        # 保单编号与客户不可修改（服务层规则），仓储只持久化可变字段
        row.product_id = policy.product_id
        row.effective_date = policy.effective_date
        row.expiry_date = policy.expiry_date
        row.remark = policy.remark
        row.updated_at = utcnow()
        await self._session.flush()
        return _to_entity(row)

    async def list_paged(
        self,
        *,
        policy_number: str | None,
        product_id: int | None,
        created_by: int | None,
        page: int,
        page_size: int,
    ) -> Page[PolicyListRow]:
        """保单台账分页查询：按保单编号模糊、险种、登记人筛选，按创建时间倒序。"""
        conditions: list[ColumnElement[bool]] = []
        if policy_number:
            conditions.append(
                PolicyModel.policy_number.like(
                    f"%{_escape_like(policy_number)}%", escape=_LIKE_ESCAPE
                )
            )
        if product_id is not None:
            conditions.append(PolicyModel.product_id == product_id)
        if created_by is not None:
            conditions.append(PolicyModel.created_by == created_by)

        total = int(
            await self._session.scalar(
                select(func.count()).select_from(PolicyModel).where(*conditions)
            )
            or 0
        )
        holder = aliased(CustomerModel)
        insured = aliased(CustomerModel)
        creator = aliased(UserModel)
        archive_stats = (
            select(
                ArchiveModel.policy_id.label("policy_id"),
                func.count().label("archive_count"),
                func.coalesce(
                    func.sum(
                        case(
                            (ArchiveModel.status == ArchiveStatus.ARCHIVED.value, 1),
                            else_=0,
                        )
                    ),
                    0,
                ).label("archived_count"),
            )
            .group_by(ArchiveModel.policy_id)
            .subquery()
        )
        stmt = (
            select(
                PolicyModel,
                ProductModel.name,
                holder.name,
                insured.name,
                creator.real_name,
                func.coalesce(archive_stats.c.archive_count, 0),
                func.coalesce(archive_stats.c.archived_count, 0),
            )
            .join(ProductModel, ProductModel.id == PolicyModel.product_id)
            .join(holder, holder.id == PolicyModel.policyholder_id)
            .join(insured, insured.id == PolicyModel.insured_id)
            .outerjoin(creator, creator.id == PolicyModel.created_by)
            .outerjoin(archive_stats, archive_stats.c.policy_id == PolicyModel.id)
            .where(*conditions)
            .order_by(PolicyModel.created_at.desc(), PolicyModel.id.desc())
            .limit(page_size)
            .offset((page - 1) * page_size)
        )
        rows = (await self._session.execute(stmt)).all()
        items = tuple(
            PolicyListRow(
                policy=_to_entity(row[0]),
                product_name=str(row[1]),
                policyholder_name=str(row[2]),
                insured_name=str(row[3]),
                created_by_name=str(row[4]) if row[4] is not None else None,
                archive_count=int(row[5]),
                archived_count=int(row[6]),
            )
            for row in rows
        )
        return Page(items=items, total=total, page=page, page_size=page_size)

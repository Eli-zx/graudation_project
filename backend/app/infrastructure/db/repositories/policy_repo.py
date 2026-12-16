"""保单仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Policy
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import Policy as PolicyModel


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

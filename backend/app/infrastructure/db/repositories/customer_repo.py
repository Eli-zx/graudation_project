"""客户仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import Customer
from app.domain.enums import IdType
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import Customer as CustomerModel

LIKE_ESCAPE = "\\"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _to_entity(row: CustomerModel) -> Customer:
    return Customer(
        id=row.id,
        name=row.name,
        id_type=IdType(row.id_type),
        id_number_encrypted=row.id_number_encrypted,
        id_number_hash=row.id_number_hash,
        id_number_masked=row.id_number_masked,
        phone=row.phone,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyCustomerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, customer_id: int) -> Customer | None:
        row = await self._session.get(CustomerModel, customer_id)
        return _to_entity(row) if row is not None else None

    async def find_by_identity(
        self, id_type: IdType, id_number_hash: str
    ) -> Customer | None:
        row = (
            await self._session.execute(
                select(CustomerModel).where(
                    CustomerModel.id_type == id_type.value,
                    CustomerModel.id_number_hash == id_number_hash,
                )
            )
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def create(
        self,
        *,
        name: str,
        id_type: IdType,
        id_number_encrypted: str,
        id_number_hash: str,
        id_number_masked: str,
        phone: str | None,
        created_by: int,
    ) -> Customer:
        now = utcnow()
        row = CustomerModel(
            name=name,
            id_type=id_type.value,
            id_number_encrypted=id_number_encrypted,
            id_number_hash=id_number_hash,
            id_number_masked=id_number_masked,
            phone=phone,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def search(
        self,
        *,
        keyword: str | None = None,
        id_type: IdType | None = None,
        id_number_hash: str | None = None,
        limit: int = 20,
    ) -> list[Customer]:
        conditions: list[ColumnElement[bool]] = []
        if keyword:
            pattern = f"%{_escape_like(keyword.strip())}%"
            conditions.append(CustomerModel.name.like(pattern, escape=LIKE_ESCAPE))
        if id_type is not None:
            conditions.append(CustomerModel.id_type == id_type.value)
        if id_number_hash is not None:
            conditions.append(CustomerModel.id_number_hash == id_number_hash)
        if not conditions:
            return []
        rows = (
            await self._session.scalars(
                select(CustomerModel)
                .where(*conditions)
                .order_by(CustomerModel.id.asc())
                .limit(max(1, limit))
            )
        ).all()
        return [_to_entity(row) for row in rows]

"""险种字典仓储的 SQLAlchemy 异步实现。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.entities import InsuranceProduct
from app.domain.enums import ProductStatus
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.models import InsuranceProduct as ProductModel


def _to_entity(row: ProductModel) -> InsuranceProduct:
    return InsuranceProduct(
        id=row.id,
        code=row.code,
        name=row.name,
        status=ProductStatus(row.status),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SqlAlchemyInsuranceProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self, *, include_disabled: bool = False) -> list[InsuranceProduct]:
        stmt = select(ProductModel).order_by(ProductModel.id.asc())
        if not include_disabled:
            stmt = stmt.where(ProductModel.status == ProductStatus.ACTIVE.value)
        rows = (await self._session.scalars(stmt)).all()
        return [_to_entity(row) for row in rows]

    async def get_by_id(self, product_id: int) -> InsuranceProduct | None:
        row = await self._session.get(ProductModel, product_id)
        return _to_entity(row) if row is not None else None

    async def get_by_code(self, code: str) -> InsuranceProduct | None:
        row = (
            await self._session.execute(select(ProductModel).where(ProductModel.code == code))
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def get_by_name(self, name: str) -> InsuranceProduct | None:
        row = (
            await self._session.execute(select(ProductModel).where(ProductModel.name == name))
        ).scalar_one_or_none()
        return _to_entity(row) if row is not None else None

    async def create(
        self, *, code: str, name: str, status: ProductStatus = ProductStatus.ACTIVE
    ) -> InsuranceProduct:
        now = utcnow()
        row = ProductModel(
            code=code,
            name=name,
            status=status.value,
            created_at=now,
            updated_at=now,
        )
        self._session.add(row)
        await self._session.flush()
        return _to_entity(row)

    async def update(self, product: InsuranceProduct) -> InsuranceProduct:
        row = await self._session.get(ProductModel, product.id)
        if row is None:
            raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")
        row.code = product.code
        row.name = product.name
        row.status = product.status.value
        row.updated_at = utcnow()
        await self._session.flush()
        return _to_entity(row)

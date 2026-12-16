"""客户搜索接口（登记时查找已有客户，返回脱敏信息）。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.deps import Actor, AppSettings, DbSession, require_permission
from app.core.security import IdNumberHasher
from app.domain.enums import IdType, PermissionCode
from app.infrastructure.db.repositories.customer_repo import SqlAlchemyCustomerRepository
from app.schemas.common import ok
from app.schemas.customer import CustomerOut
from app.services import customer_service

router = APIRouter(prefix="/customers", tags=["customers"])

ArchiveCreateActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_CREATE.value))
]


@router.get("/search")
async def search_customers(
    actor: ArchiveCreateActor,
    session: DbSession,
    settings: AppSettings,
    keyword: Annotated[str | None, Query(max_length=100)] = None,
    id_type: IdType | None = None,
    id_number: Annotated[str | None, Query(max_length=64)] = None,
) -> dict[str, object]:
    customers = await customer_service.search_customers(
        customer_repo=SqlAlchemyCustomerRepository(session),
        keyword=keyword,
        id_type=id_type,
        id_number=id_number,
        hasher=IdNumberHasher(settings.id_hash_secret),
        limit=20,
    )
    data = [
        CustomerOut(
            id=customer.id,
            name=customer.name,
            id_type=customer.id_type.value,
            id_number_masked=customer.id_number_masked,
            phone=customer.phone,
        ).model_dump()
        for customer in customers
    ]
    return ok(data)

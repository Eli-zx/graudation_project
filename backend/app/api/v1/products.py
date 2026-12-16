"""险种字典接口：查询需登录；新增/编辑/启停需 product:manage。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from app.core.deps import Actor, DbSession, require_permission
from app.domain.entities import InsuranceProduct
from app.domain.enums import PermissionCode
from app.domain.errors import AuthError, ErrorCode
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.product_repo import (
    SqlAlchemyInsuranceProductRepository,
)
from app.schemas.common import iso_utc, ok
from app.schemas.product import (
    CreateProductRequest,
    ProductOut,
    SetProductStatusRequest,
    UpdateProductRequest,
)
from app.services import product_service

router = APIRouter(prefix="/products", tags=["products"])

AuthenticatedActor = Annotated[Actor, Depends(require_permission())]
ProductManageActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.PRODUCT_MANAGE.value))
]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


def _product_out(product: InsuranceProduct) -> ProductOut:
    return ProductOut(
        id=product.id,
        code=product.code,
        name=product.name,
        status=product.status.value,
        created_at=iso_utc(product.created_at),
        updated_at=iso_utc(product.updated_at),
    )


@router.get("")
async def list_products(
    actor: AuthenticatedActor,
    session: DbSession,
    include_disabled: bool = False,
) -> dict[str, object]:
    if include_disabled and not actor.has_permission(PermissionCode.PRODUCT_MANAGE.value):
        raise AuthError(ErrorCode.FORBIDDEN)
    products = await product_service.list_products(
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        include_disabled=include_disabled,
    )
    return ok([_product_out(product).model_dump() for product in products])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product(
    payload: CreateProductRequest,
    request: Request,
    actor: ProductManageActor,
    session: DbSession,
) -> dict[str, object]:
    product = await product_service.create_product(
        session,
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        code=payload.code,
        name=payload.name,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_product_out(product).model_dump())


@router.put("/{product_id}")
async def update_product(
    product_id: int,
    payload: UpdateProductRequest,
    request: Request,
    actor: ProductManageActor,
    session: DbSession,
) -> dict[str, object]:
    product = await product_service.update_product(
        session,
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        product_id=product_id,
        code=payload.code,
        name=payload.name,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_product_out(product).model_dump())


@router.patch("/{product_id}/status")
async def set_product_status(
    product_id: int,
    payload: SetProductStatusRequest,
    request: Request,
    actor: ProductManageActor,
    session: DbSession,
) -> dict[str, object]:
    product = await product_service.set_product_status(
        session,
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        product_id=product_id,
        status=payload.status,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_product_out(product).model_dump())

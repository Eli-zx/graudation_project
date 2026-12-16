"""险种字典应用服务：列表、新增、编辑、启停；写操作负责事务提交与审计。"""

from __future__ import annotations

import re
from dataclasses import replace

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.domain.entities import InsuranceProduct
from app.domain.enums import AuditAction, AuditResourceType, AuditResult, ProductStatus
from app.domain.errors import DomainError, ErrorCode
from app.domain.repositories import (
    AuditRepository,
    InsuranceProductRepository,
)

_CODE_PATTERN = re.compile(r"^[A-Za-z0-9_]{2,50}$")


def _validate_code(code: str) -> str:
    value = code.strip()
    if not _CODE_PATTERN.match(value):
        message = "险种编码须为 2~50 位字母、数字或下划线"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "code", "message": message}],
        )
    return value


def _validate_name(name: str) -> str:
    value = name.strip()
    if not 1 <= len(value) <= 100:
        message = "险种名称长度须为 1~100 个字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "name", "message": message}],
        )
    return value


async def list_products(
    *, product_repo: InsuranceProductRepository, include_disabled: bool = False
) -> list[InsuranceProduct]:
    return await product_repo.list(include_disabled=include_disabled)


async def create_product(
    session: AsyncSession,
    *,
    product_repo: InsuranceProductRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    code: str,
    name: str,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> InsuranceProduct:
    code = _validate_code(code)
    name = _validate_name(name)

    if await product_repo.get_by_code(code) is not None:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种编码已存在")
    if await product_repo.get_by_name(name) is not None:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种名称已存在")

    try:
        async with session.begin_nested():
            product = await product_repo.create(code=code, name=name)
    except IntegrityError as exc:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种编码或名称已存在") from exc

    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.PRODUCT_CREATE,
        resource_type=AuditResourceType.PRODUCT,
        resource_id=str(product.id),
        result=AuditResult.SUCCESS,
        detail={"code": product.code, "name": product.name},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return product


async def update_product(
    session: AsyncSession,
    *,
    product_repo: InsuranceProductRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    product_id: int,
    code: str,
    name: str,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> InsuranceProduct:
    product = await product_repo.get_by_id(product_id)
    if product is None:
        raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")

    code = _validate_code(code)
    name = _validate_name(name)

    same_code = await product_repo.get_by_code(code)
    if same_code is not None and same_code.id != product.id:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种编码已存在")
    same_name = await product_repo.get_by_name(name)
    if same_name is not None and same_name.id != product.id:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种名称已存在")

    try:
        updated = await product_repo.update(replace(product, code=code, name=name))
    except IntegrityError as exc:
        raise DomainError(ErrorCode.DUPLICATE_RESOURCE, "险种编码或名称已存在") from exc

    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.PRODUCT_UPDATE,
        resource_type=AuditResourceType.PRODUCT,
        resource_id=str(product_id),
        result=AuditResult.SUCCESS,
        detail={"code": updated.code, "name": updated.name},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return updated


async def set_product_status(
    session: AsyncSession,
    *,
    product_repo: InsuranceProductRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    product_id: int,
    status: ProductStatus,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> InsuranceProduct:
    product = await product_repo.get_by_id(product_id)
    if product is None:
        raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")

    updated = await product_repo.update(replace(product, status=status))
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.PRODUCT_STATUS,
        resource_type=AuditResourceType.PRODUCT,
        resource_id=str(product_id),
        result=AuditResult.SUCCESS,
        detail={"status": status.value},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return updated

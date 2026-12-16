"""客户应用服务：登记时搜索（脱敏）、按证件号摘要复用或新建客户（加密+摘要+脱敏入库）。"""

from __future__ import annotations

import re

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import FernetCipher, IdNumberHasher
from app.domain.entities import Customer
from app.domain.enums import IdType
from app.domain.errors import DomainError, ErrorCode
from app.domain.identity import mask_id_number, validate_id_number
from app.domain.repositories import CustomerRepository

_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


def _normalize_customer_phone(phone: str | None) -> str | None:
    if phone is None:
        return None
    value = phone.strip()
    if not value:
        return None
    if not _PHONE_PATTERN.match(value):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "联系电话格式不正确",
            errors=[{"field": "phone", "message": "联系电话格式不正确"}],
        )
    return value


async def search_customers(
    *,
    customer_repo: CustomerRepository,
    keyword: str | None,
    id_type: IdType | None,
    id_number: str | None,
    hasher: IdNumberHasher,
    limit: int = 20,
) -> list[Customer]:
    keyword = keyword.strip() if keyword else None
    id_number = id_number.strip() if id_number else None
    if not keyword and not id_number:
        message = "请提供姓名关键字或完整证件号"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "keyword", "message": message}],
        )

    id_number_hash: str | None = None
    search_id_type: IdType | None = None
    if id_number:
        if id_type is None:
            message = "按证件号查询时需指定证件类型"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "id_type", "message": message}],
            )
        normalized = validate_id_number(id_type, id_number)
        id_number_hash = hasher.hash(normalized)
        search_id_type = id_type

    return await customer_repo.search(
        keyword=keyword or None,
        id_type=search_id_type,
        id_number_hash=id_number_hash,
        limit=limit,
    )


async def find_or_create_customer(
    session: AsyncSession,
    *,
    customer_repo: CustomerRepository,
    created_by: int,
    name: str,
    id_type: IdType,
    id_number: str,
    phone: str | None,
    cipher: FernetCipher,
    hasher: IdNumberHasher,
) -> Customer:
    """按 (id_type, 证件号摘要) 复用已有客户；不存在则加密/摘要/脱敏后新建。

    已存在客户不覆盖姓名与电话（登记时忽略新传入值）。
    """
    trimmed_name = name.strip()
    if not 1 <= len(trimmed_name) <= 100:
        message = "客户姓名长度须为 1~100 个字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "name", "message": message}],
        )
    normalized_phone = _normalize_customer_phone(phone)
    normalized_id = validate_id_number(id_type, id_number)
    id_hash = hasher.hash(normalized_id)

    existing = await customer_repo.find_by_identity(id_type, id_hash)
    if existing is not None:
        return existing

    encrypted = cipher.encrypt(normalized_id)
    masked = mask_id_number(normalized_id)
    try:
        async with session.begin_nested():
            return await customer_repo.create(
                name=trimmed_name,
                id_type=id_type,
                id_number_encrypted=encrypted,
                id_number_hash=id_hash,
                id_number_masked=masked,
                phone=normalized_phone,
                created_by=created_by,
            )
    except IntegrityError:
        # 并发下另一请求已创建同一证件号客户：回查复用
        existing = await customer_repo.find_by_identity(id_type, id_hash)
        if existing is not None:
            return existing
        raise

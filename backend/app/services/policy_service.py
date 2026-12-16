"""保单应用服务：业务登记（客户复用/新建 + 保单）、按编号定位、详情、修改。"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.core.security import FernetCipher, IdNumberHasher
from app.domain.entities import ContractArchive, Customer, InsuranceProduct, Policy
from app.domain.enums import (
    AuditAction,
    AuditResourceType,
    AuditResult,
    IdType,
    ProductStatus,
)
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.domain.repositories import (
    ArchiveRepository,
    AuditRepository,
    CustomerRepository,
    InsuranceProductRepository,
    PolicyRepository,
)
from app.services import customer_service

_POLICY_NUMBER_PATTERN = re.compile(r"^[A-Za-z0-9_\-]{4,50}$")


@dataclass(frozen=True, slots=True)
class CustomerInput:
    """客户引用：已有客户传 customer_id；否则传内联新建/复用信息。"""

    customer_id: int | None = None
    name: str | None = None
    id_type: IdType | None = None
    id_number: str | None = None
    phone: str | None = None


@dataclass(frozen=True, slots=True)
class PolicyDetail:
    policy: Policy
    product: InsuranceProduct
    policyholder: Customer
    insured: Customer
    archives: tuple[ContractArchive, ...]


async def _resolve_customer(
    session: AsyncSession,
    *,
    customer_repo: CustomerRepository,
    actor_id: int,
    customer_input: CustomerInput,
    field_name: str,
    cipher: FernetCipher,
    hasher: IdNumberHasher,
) -> Customer:
    if customer_input.customer_id is not None:
        customer = await customer_repo.get_by_id(customer_input.customer_id)
        if customer is None:
            raise DomainError(ErrorCode.NOT_FOUND, "客户不存在")
        return customer
    if (
        customer_input.name is None
        or customer_input.id_type is None
        or customer_input.id_number is None
    ):
        message = "需提供已有客户 ID 或完整的新客户信息"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": field_name, "message": message}],
        )
    return await customer_service.find_or_create_customer(
        session,
        customer_repo=customer_repo,
        created_by=actor_id,
        name=customer_input.name,
        id_type=customer_input.id_type,
        id_number=customer_input.id_number,
        phone=customer_input.phone,
        cipher=cipher,
        hasher=hasher,
    )


async def _compose_detail(
    policy: Policy,
    *,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    archive_repo: ArchiveRepository,
) -> PolicyDetail:
    product = await product_repo.get_by_id(policy.product_id)
    if product is None:
        raise InfrastructureError("保单关联的险种数据缺失")
    policyholder = await customer_repo.get_by_id(policy.policyholder_id)
    insured = await customer_repo.get_by_id(policy.insured_id)
    if policyholder is None or insured is None:
        raise InfrastructureError("保单关联的客户数据缺失")
    archives = tuple(await archive_repo.list_by_policy(policy.id))
    return PolicyDetail(
        policy=policy,
        product=product,
        policyholder=policyholder,
        insured=insured,
        archives=archives,
    )


async def register_policy(
    session: AsyncSession,
    *,
    policy_repo: PolicyRepository,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    policy_number: str,
    product_id: int,
    effective_date: date,
    expiry_date: date,
    remark: str | None,
    policyholder: CustomerInput,
    insured: CustomerInput,
    cipher: FernetCipher,
    hasher: IdNumberHasher,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> PolicyDetail:
    policy_number = policy_number.strip()
    if not _POLICY_NUMBER_PATTERN.match(policy_number):
        message = "保单编号须为 4~50 位字母、数字、下划线或连字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "policy_number", "message": message}],
        )
    if remark is not None and len(remark) > 500:
        message = "备注长度不能超过 500 个字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "remark", "message": message}],
        )
    if expiry_date < effective_date:
        message = "终止日期不能早于生效日期"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "expiry_date", "message": message}],
        )

    product = await product_repo.get_by_id(product_id)
    if product is None:
        raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")
    if product.status is not ProductStatus.ACTIVE:
        message = "险种已停用，不能用于新登记"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "product_id", "message": message}],
        )

    if await policy_repo.get_by_number(policy_number) is not None:
        raise DomainError(ErrorCode.POLICY_NUMBER_EXISTS)

    resolved_holder = await _resolve_customer(
        session,
        customer_repo=customer_repo,
        actor_id=actor.id,
        customer_input=policyholder,
        field_name="policyholder",
        cipher=cipher,
        hasher=hasher,
    )
    resolved_insured = await _resolve_customer(
        session,
        customer_repo=customer_repo,
        actor_id=actor.id,
        customer_input=insured,
        field_name="insured",
        cipher=cipher,
        hasher=hasher,
    )

    try:
        async with session.begin_nested():
            policy = await policy_repo.create(
                policy_number=policy_number,
                product_id=product_id,
                policyholder_id=resolved_holder.id,
                insured_id=resolved_insured.id,
                effective_date=effective_date,
                expiry_date=expiry_date,
                remark=remark,
                created_by=actor.id,
            )
    except IntegrityError as exc:
        raise DomainError(ErrorCode.POLICY_NUMBER_EXISTS) from exc

    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.POLICY_REGISTER,
        resource_type=AuditResourceType.POLICY,
        resource_id=str(policy.id),
        result=AuditResult.SUCCESS,
        detail={"policy_number": policy.policy_number, "product_id": product.id},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return PolicyDetail(
        policy=policy,
        product=product,
        policyholder=resolved_holder,
        insured=resolved_insured,
        archives=(),
    )


async def get_policy_detail(
    *,
    policy_id: int,
    policy_repo: PolicyRepository,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    archive_repo: ArchiveRepository,
) -> PolicyDetail:
    policy = await policy_repo.get_by_id(policy_id)
    if policy is None:
        raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")
    return await _compose_detail(
        policy,
        product_repo=product_repo,
        customer_repo=customer_repo,
        archive_repo=archive_repo,
    )


async def lookup_policy(
    *,
    policy_number: str,
    policy_repo: PolicyRepository,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    archive_repo: ArchiveRepository,
) -> PolicyDetail:
    number = policy_number.strip()
    if not number:
        message = "请输入保单编号"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "policy_number", "message": message}],
        )
    policy = await policy_repo.get_by_number(number)
    if policy is None:
        raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")
    return await _compose_detail(
        policy,
        product_repo=product_repo,
        customer_repo=customer_repo,
        archive_repo=archive_repo,
    )


async def update_policy(
    session: AsyncSession,
    *,
    policy_repo: PolicyRepository,
    product_repo: InsuranceProductRepository,
    customer_repo: CustomerRepository,
    archive_repo: ArchiveRepository,
    audit_repo: AuditRepository,
    actor: Actor,
    policy_id: int,
    product_id: int | None = None,
    effective_date: date | None = None,
    expiry_date: date | None = None,
    remark: str | None = None,
    remark_provided: bool = False,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> PolicyDetail:
    policy = await policy_repo.get_by_id(policy_id)
    if policy is None:
        raise DomainError(ErrorCode.NOT_FOUND, "保单不存在")

    if await archive_repo.exists_archived_for_policy(policy_id):
        raise DomainError(ErrorCode.POLICY_LOCKED_BY_ARCHIVED)

    new_product_id = policy.product_id
    if product_id is not None and product_id != policy.product_id:
        new_product = await product_repo.get_by_id(product_id)
        if new_product is None:
            raise DomainError(ErrorCode.NOT_FOUND, "险种不存在")
        if new_product.status is not ProductStatus.ACTIVE:
            message = "险种已停用，不能用于保单"
            raise DomainError(
                ErrorCode.VALIDATION_ERROR,
                message,
                errors=[{"field": "product_id", "message": message}],
            )
        new_product_id = product_id

    new_effective = effective_date if effective_date is not None else policy.effective_date
    new_expiry = expiry_date if expiry_date is not None else policy.expiry_date
    if new_expiry < new_effective:
        message = "终止日期不能早于生效日期"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "expiry_date", "message": message}],
        )

    new_remark = remark if remark_provided else policy.remark
    if new_remark is not None and len(new_remark) > 500:
        message = "备注长度不能超过 500 个字符"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "remark", "message": message}],
        )

    changed: list[str] = []
    if new_product_id != policy.product_id:
        changed.append("product_id")
    if new_effective != policy.effective_date:
        changed.append("effective_date")
    if new_expiry != policy.expiry_date:
        changed.append("expiry_date")
    if new_remark != policy.remark:
        changed.append("remark")

    updated = await policy_repo.update(
        replace(
            policy,
            product_id=new_product_id,
            effective_date=new_effective,
            expiry_date=new_expiry,
            remark=new_remark,
        )
    )
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.POLICY_UPDATE,
        resource_type=AuditResourceType.POLICY,
        resource_id=str(policy_id),
        result=AuditResult.SUCCESS,
        detail={"changed": changed},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return await _compose_detail(
        updated,
        product_repo=product_repo,
        customer_repo=customer_repo,
        archive_repo=archive_repo,
    )

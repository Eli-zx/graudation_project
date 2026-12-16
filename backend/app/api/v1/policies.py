"""保单接口：业务登记、按编号定位、详情、修改。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.core.deps import Actor, AppSettings, DbSession, require_permission
from app.core.security import FernetCipher, IdNumberHasher
from app.domain.entities import Customer
from app.domain.enums import PermissionCode
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.customer_repo import SqlAlchemyCustomerRepository
from app.infrastructure.db.repositories.policy_repo import SqlAlchemyPolicyRepository
from app.infrastructure.db.repositories.product_repo import (
    SqlAlchemyInsuranceProductRepository,
)
from app.schemas.common import iso_utc, ok
from app.schemas.policy import (
    ArchiveBrief,
    CustomerBrief,
    ExistingCustomerRef,
    NewCustomerRef,
    PolicyOut,
    PolicyProductBrief,
    RegisterPolicyRequest,
    UpdatePolicyRequest,
)
from app.services import policy_service
from app.services.policy_service import CustomerInput, PolicyDetail

router = APIRouter(prefix="/policies", tags=["policies"])

ArchiveCreateActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_CREATE.value))
]
ArchiveViewActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_VIEW.value))
]
ArchiveUpdateActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_UPDATE.value))
]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


def _customer_input(ref: ExistingCustomerRef | NewCustomerRef) -> CustomerInput:
    if isinstance(ref, ExistingCustomerRef):
        return CustomerInput(customer_id=ref.customer_id)
    return CustomerInput(
        name=ref.name,
        id_type=ref.id_type,
        id_number=ref.id_number,
        phone=ref.phone,
    )


def _customer_brief(customer: Customer) -> CustomerBrief:
    return CustomerBrief(
        id=customer.id,
        name=customer.name,
        id_type=customer.id_type.value,
        id_number_masked=customer.id_number_masked,
        phone=customer.phone,
    )


def _policy_out(detail: PolicyDetail) -> PolicyOut:
    policy = detail.policy
    return PolicyOut(
        id=policy.id,
        policy_number=policy.policy_number,
        product=PolicyProductBrief(
            id=detail.product.id,
            code=detail.product.code,
            name=detail.product.name,
            status=detail.product.status.value,
        ),
        effective_date=policy.effective_date.isoformat(),
        expiry_date=policy.expiry_date.isoformat(),
        remark=policy.remark,
        policyholder=_customer_brief(detail.policyholder),
        insured=_customer_brief(detail.insured),
        archives=[
            ArchiveBrief(
                id=archive.id,
                contract_name=archive.contract_name,
                category=archive.category.value,
                status=archive.status.value,
                registered_at=iso_utc(archive.registered_at),
                archived_at=(
                    iso_utc(archive.archived_at) if archive.archived_at is not None else None
                ),
            )
            for archive in detail.archives
        ],
        created_by=policy.created_by,
        created_at=iso_utc(policy.created_at),
        updated_at=iso_utc(policy.updated_at),
    )


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register_policy(
    payload: RegisterPolicyRequest,
    request: Request,
    actor: ArchiveCreateActor,
    session: DbSession,
    settings: AppSettings,
) -> dict[str, object]:
    detail = await policy_service.register_policy(
        session,
        policy_repo=SqlAlchemyPolicyRepository(session),
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        customer_repo=SqlAlchemyCustomerRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        policy_number=payload.policy_number,
        product_id=payload.product_id,
        effective_date=payload.effective_date,
        expiry_date=payload.expiry_date,
        remark=payload.remark,
        policyholder=_customer_input(payload.policyholder),
        insured=_customer_input(payload.insured),
        cipher=FernetCipher(settings.fernet_key),
        hasher=IdNumberHasher(settings.id_hash_secret),
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_policy_out(detail).model_dump())


@router.get("/lookup")
async def lookup_policy(
    policy_number: Annotated[str, Query(min_length=1, max_length=50)],
    actor: ArchiveCreateActor,
    session: DbSession,
) -> dict[str, object]:
    detail = await policy_service.lookup_policy(
        policy_number=policy_number,
        policy_repo=SqlAlchemyPolicyRepository(session),
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        customer_repo=SqlAlchemyCustomerRepository(session),
        archive_repo=SqlAlchemyArchiveRepository(session),
    )
    return ok(_policy_out(detail).model_dump())


@router.get("/{policy_id}")
async def get_policy(
    policy_id: int,
    actor: ArchiveViewActor,
    session: DbSession,
) -> dict[str, object]:
    detail = await policy_service.get_policy_detail(
        policy_id=policy_id,
        policy_repo=SqlAlchemyPolicyRepository(session),
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        customer_repo=SqlAlchemyCustomerRepository(session),
        archive_repo=SqlAlchemyArchiveRepository(session),
    )
    return ok(_policy_out(detail).model_dump())


@router.patch("/{policy_id}")
async def update_policy(
    policy_id: int,
    payload: UpdatePolicyRequest,
    request: Request,
    actor: ArchiveUpdateActor,
    session: DbSession,
) -> dict[str, object]:
    provided = payload.model_fields_set
    detail = await policy_service.update_policy(
        session,
        policy_repo=SqlAlchemyPolicyRepository(session),
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        customer_repo=SqlAlchemyCustomerRepository(session),
        archive_repo=SqlAlchemyArchiveRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        actor=actor,
        policy_id=policy_id,
        product_id=payload.product_id if "product_id" in provided else None,
        effective_date=(
            payload.effective_date if "effective_date" in provided else None
        ),
        expiry_date=payload.expiry_date if "expiry_date" in provided else None,
        remark=payload.remark if "remark" in provided else None,
        remark_provided="remark" in provided,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_policy_out(detail).model_dump())

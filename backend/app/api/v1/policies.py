"""保单接口：业务登记、按编号定位、详情、修改。"""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile, status
from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from app.api.v1.deps import StorageDep
from app.core.deps import Actor, AppSettings, DbSession, require_permission
from app.core.security import FernetCipher, IdNumberHasher
from app.domain.entities import ContractArchive, Customer
from app.domain.enums import PermissionCode
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.infrastructure.db.repositories.customer_repo import SqlAlchemyCustomerRepository
from app.infrastructure.db.repositories.policy_repo import SqlAlchemyPolicyRepository
from app.infrastructure.db.repositories.product_repo import (
    SqlAlchemyInsuranceProductRepository,
)
from app.infrastructure.db.repositories.status_log_repo import (
    SqlAlchemyStatusLogRepository,
)
from app.schemas.archive import ArchiveOut, UploadMetadata
from app.schemas.common import iso_utc, ok
from app.schemas.policy import (
    ArchiveBrief,
    CustomerBrief,
    ExistingCustomerRef,
    NewCustomerRef,
    PolicyListItemOut,
    PolicyOut,
    PolicyProductBrief,
    RegisterPolicyRequest,
    UpdatePolicyRequest,
)
from app.services import archive_service, policy_query_service, policy_service
from app.services.archive_service import ArchiveUploadSpec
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

_metadata_adapter: TypeAdapter[list[UploadMetadata]] = TypeAdapter(list[UploadMetadata])


def _archive_out(archive: ContractArchive) -> ArchiveOut:
    return ArchiveOut(
        id=archive.id,
        policy_id=archive.policy_id,
        contract_name=archive.contract_name,
        category=archive.category.value,
        original_filename=archive.original_filename,
        file_ext=archive.file_ext,
        mime_type=archive.mime_type,
        file_size=archive.file_size,
        sha256=archive.sha256,
        status=archive.status.value,
        registered_by=archive.registered_by,
        registered_at=iso_utc(archive.registered_at),
        archived_at=(
            iso_utc(archive.archived_at) if archive.archived_at is not None else None
        ),
        remark=archive.remark,
        created_at=iso_utc(archive.created_at),
        updated_at=iso_utc(archive.updated_at),
    )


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


@router.post("/{policy_id}/archives", status_code=status.HTTP_201_CREATED)
async def upload_archives(
    policy_id: int,
    request: Request,
    actor: ArchiveCreateActor,
    session: DbSession,
    storage: StorageDep,
    settings: AppSettings,
    metadata: Annotated[str, Form(...)],
    files: Annotated[list[UploadFile], File(...)],
) -> dict[str, object]:
    try:
        parsed = json.loads(metadata)
        items = _metadata_adapter.validate_python(parsed)
    except (json.JSONDecodeError, PydanticValidationError) as exc:
        message = "metadata 格式不正确"
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            message,
            errors=[{"field": "metadata", "message": message}],
        ) from exc

    specs = [
        ArchiveUploadSpec(
            contract_name=item.contract_name,
            category=item.category,
            remark=item.remark,
        )
        for item in items
    ]
    archives = await archive_service.upload_archives(
        session,
        policy_id=policy_id,
        specs=specs,
        uploads=files,
        actor=actor,
        policy_repo=SqlAlchemyPolicyRepository(session),
        archive_repo=SqlAlchemyArchiveRepository(session),
        status_log_repo=SqlAlchemyStatusLogRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        storage=storage,
        max_bytes=settings.max_upload_size_bytes,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok([_archive_out(archive).model_dump() for archive in archives])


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


@router.get("")
async def list_policies(
    actor: ArchiveViewActor,
    session: DbSession,
    policy_number: Annotated[str | None, Query(max_length=50)] = None,
    product_id: Annotated[int | None, Query()] = None,
    created_by: Annotated[int | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, object]:
    result = await policy_query_service.list_policies(
        policy_number=policy_number,
        product_id=product_id,
        created_by=created_by,
        page=page,
        page_size=page_size,
        policy_repo=SqlAlchemyPolicyRepository(session),
    )
    items = [
        PolicyListItemOut(
            id=row.policy.id,
            policy_number=row.policy.policy_number,
            product_id=row.policy.product_id,
            product_name=row.product_name,
            policyholder_name=row.policyholder_name,
            insured_name=row.insured_name,
            effective_date=row.policy.effective_date.isoformat(),
            expiry_date=row.policy.expiry_date.isoformat(),
            archive_count=row.archive_count,
            archived_count=row.archived_count,
            created_by=row.policy.created_by,
            created_by_name=row.created_by_name,
            created_at=iso_utc(row.policy.created_at),
            updated_at=iso_utc(row.policy.updated_at),
            remark=row.policy.remark,
        ).model_dump()
        for row in result.items
    ]
    return ok(
        {
            "items": items,
            "total": result.total,
            "page": result.page,
            "page_size": result.page_size,
        }
    )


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

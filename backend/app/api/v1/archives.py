"""合同档案接口：详情、编辑、删除、状态流转、在线预览与原始文件下载。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.api.v1.deps import OfdConverterDep, StorageDep
from app.core.deps import Actor, AppSettings, DbSession, require_permission
from app.core.security import IdNumberHasher
from app.domain.entities import ArchiveSearchRow, ContractArchive
from app.domain.enums import PermissionCode
from app.domain.filters import parse_archive_filter
from app.domain.storage import Storage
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
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository
from app.schemas.archive import (
    ArchiveDetailOut,
    ArchiveListItemOut,
    ArchiveListOut,
    ArchiveOut,
    ArchivePolicyOut,
    RegistrarOut,
    StatusChangeRequest,
    StatusLogOut,
    UpdateArchiveRequest,
)
from app.schemas.common import iso_utc, ok
from app.schemas.policy import CustomerBrief, PolicyProductBrief
from app.services import archive_query_service, archive_service, file_access_service
from app.services.archive_service import ArchiveDetail, ArchiveUpdate
from app.services.file_access_service import FileStream

router = APIRouter(prefix="/archives", tags=["archives"])

ArchiveViewActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_VIEW.value))
]
ArchiveUpdateActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_UPDATE.value))
]
ArchiveDeleteActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_DELETE.value))
]
ArchiveStatusActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.ARCHIVE_STATUS.value))
]
FilePreviewActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.FILE_PREVIEW.value))
]
FileDownloadActor = Annotated[
    Actor, Depends(require_permission(PermissionCode.FILE_DOWNLOAD.value))
]


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else None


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


def _detail_out(detail: ArchiveDetail) -> ArchiveDetailOut:
    archive = detail.archive
    policy = detail.policy
    base = _archive_out(archive)
    return ArchiveDetailOut(
        **base.model_dump(),
        registered_by_name=detail.registered_by_name,
        policy=ArchivePolicyOut(
            id=policy.id,
            policy_number=policy.policy_number,
            effective_date=policy.effective_date.isoformat(),
            expiry_date=policy.expiry_date.isoformat(),
            remark=policy.remark,
        ),
        product=PolicyProductBrief(
            id=detail.product.id,
            code=detail.product.code,
            name=detail.product.name,
            status=detail.product.status.value,
        ),
        policyholder=CustomerBrief(
            id=detail.policyholder.id,
            name=detail.policyholder.name,
            id_type=detail.policyholder.id_type.value,
            id_number_masked=detail.policyholder.id_number_masked,
            phone=detail.policyholder.phone,
        ),
        insured=CustomerBrief(
            id=detail.insured.id,
            name=detail.insured.name,
            id_type=detail.insured.id_type.value,
            id_number_masked=detail.insured.id_number_masked,
            phone=detail.insured.phone,
        ),
        status_logs=[
            StatusLogOut(
                action=view.log.action.value,
                from_status=(
                    view.log.from_status.value
                    if view.log.from_status is not None
                    else None
                ),
                to_status=view.log.to_status.value,
                reason=view.log.reason,
                operator_id=view.log.operator_id,
                operator_name=view.operator_name,
                created_at=iso_utc(view.log.created_at),
            )
            for view in detail.status_logs
        ],
    )


async def _load_detail(session: DbSession, archive_id: int) -> ArchiveDetail:
    return await archive_service.get_detail(
        archive_id=archive_id,
        archive_repo=SqlAlchemyArchiveRepository(session),
        policy_repo=SqlAlchemyPolicyRepository(session),
        product_repo=SqlAlchemyInsuranceProductRepository(session),
        customer_repo=SqlAlchemyCustomerRepository(session),
        status_log_repo=SqlAlchemyStatusLogRepository(session),
        user_repo=SqlAlchemyUserRepository(session),
    )


def _content_disposition(disposition: str, filename: str, file_ext: str) -> str:
    fallback_prefix = "preview" if disposition == "inline" else "download"
    fallback = f"{fallback_prefix}.{file_ext}" if file_ext else fallback_prefix
    encoded = quote(filename, safe="")
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"


def _stream_response(
    stream: FileStream, storage: Storage, disposition: str
) -> StreamingResponse:
    ext = Path(stream.filename).suffix.lstrip(".") or "bin"
    headers = {
        "Content-Disposition": _content_disposition(disposition, stream.filename, ext),
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store, private",
    }
    return StreamingResponse(
        storage.iter_chunks(stream.object_key, stream.chunk_size),
        media_type=stream.media_type,
        headers=headers,
    )


def _list_item_out(row: ArchiveSearchRow, actor: Actor) -> ArchiveListItemOut:
    archive = row.archive
    return ArchiveListItemOut(
        id=archive.id,
        policy_number=row.policy_number,
        contract_name=archive.contract_name,
        category=archive.category.value,
        file_ext=archive.file_ext,
        file_size=archive.file_size,
        status=archive.status.value,
        policyholder_name=row.policyholder_name,
        insured_name=row.insured_name,
        product_name=row.product_name,
        registered_by_name=row.registered_by_name,
        registered_at=iso_utc(archive.registered_at),
        archived_at=(
            iso_utc(archive.archived_at) if archive.archived_at is not None else None
        ),
        can_preview=actor.has_permission(PermissionCode.FILE_PREVIEW.value),
        can_download=actor.has_permission(PermissionCode.FILE_DOWNLOAD.value),
    )


@router.get("")
async def list_archives(
    actor: ArchiveViewActor,
    session: DbSession,
    settings: AppSettings,
    policy_number: Annotated[str | None, Query(max_length=50)] = None,
    policy_number_mode: Annotated[str, Query()] = "exact",
    contract_name: Annotated[str | None, Query(max_length=200)] = None,
    product_id: Annotated[int | None, Query()] = None,
    policyholder_name: Annotated[str | None, Query(max_length=100)] = None,
    insured_name: Annotated[str | None, Query(max_length=100)] = None,
    id_number: Annotated[str | None, Query(max_length=64)] = None,
    status: Annotated[str | None, Query(max_length=200)] = None,
    registered_by: Annotated[int | None, Query()] = None,
    registered_from: Annotated[str | None, Query()] = None,
    registered_to: Annotated[str | None, Query()] = None,
    archived_from: Annotated[str | None, Query()] = None,
    archived_to: Annotated[str | None, Query()] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    sort_by: Annotated[str, Query()] = "registered_at",
    sort_order: Annotated[str, Query()] = "desc",
) -> dict[str, object]:
    archive_filter = parse_archive_filter(
        policy_number=policy_number,
        policy_number_mode=policy_number_mode,
        contract_name=contract_name,
        product_id=product_id,
        policyholder_name=policyholder_name,
        insured_name=insured_name,
        id_number=id_number,
        status=status,
        registered_by=registered_by,
        registered_from=registered_from,
        registered_to=registered_to,
        archived_from=archived_from,
        archived_to=archived_to,
        sort_by=sort_by,
        sort_order=sort_order,
    )
    result = await archive_query_service.search_archives(
        archive_filter=archive_filter,
        page=page,
        page_size=page_size,
        archive_repo=SqlAlchemyArchiveRepository(session),
        hasher=IdNumberHasher(settings.id_hash_secret),
    )
    data = ArchiveListOut(
        items=[_list_item_out(row, actor) for row in result.items],
        total=result.total,
        page=result.page,
        page_size=result.page_size,
    )
    return ok(data.model_dump())


@router.get("/registrars")
async def list_registrars(
    actor: ArchiveViewActor,
    session: DbSession,
) -> dict[str, object]:
    rows = await archive_query_service.list_registrars(
        archive_repo=SqlAlchemyArchiveRepository(session)
    )
    return ok(
        [
            RegistrarOut(user_id=user_id, real_name=real_name).model_dump()
            for user_id, real_name in rows
        ]
    )


@router.get("/{archive_id}")
async def get_archive(
    archive_id: int,
    actor: ArchiveViewActor,
    session: DbSession,
) -> dict[str, object]:
    detail = await _load_detail(session, archive_id)
    return ok(_detail_out(detail).model_dump())


@router.patch("/{archive_id}")
async def update_archive(
    archive_id: int,
    payload: UpdateArchiveRequest,
    request: Request,
    actor: ArchiveUpdateActor,
    session: DbSession,
) -> dict[str, object]:
    provided = payload.model_fields_set
    update = ArchiveUpdate(
        contract_name=(
            payload.contract_name
            if "contract_name" in provided and payload.contract_name is not None
            else None
        ),
        category=(
            payload.category
            if "category" in provided and payload.category is not None
            else None
        ),
        remark=payload.remark if "remark" in provided and payload.remark is not None else None,
        clear_remark=("remark" in provided and payload.remark is None),
    )
    updated = await archive_service.update_archive(
        session,
        archive_id=archive_id,
        actor=actor,
        update=update,
        archive_repo=SqlAlchemyArchiveRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok(_archive_out(updated).model_dump())


@router.delete("/{archive_id}")
async def delete_archive(
    archive_id: int,
    request: Request,
    actor: ArchiveDeleteActor,
    session: DbSession,
    storage: StorageDep,
) -> dict[str, object]:
    cleanup_failed = await archive_service.delete_archive(
        session,
        archive_id=archive_id,
        actor=actor,
        archive_repo=SqlAlchemyArchiveRepository(session),
        status_log_repo=SqlAlchemyStatusLogRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        storage=storage,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return ok({"deleted": True, "storage_cleanup_failed": cleanup_failed})


@router.post("/{archive_id}/status")
async def change_status(
    archive_id: int,
    payload: StatusChangeRequest,
    request: Request,
    actor: ArchiveStatusActor,
    session: DbSession,
) -> dict[str, object]:
    await archive_service.change_status(
        session,
        archive_id=archive_id,
        action=payload.action,
        reason=payload.reason,
        actor=actor,
        archive_repo=SqlAlchemyArchiveRepository(session),
        status_log_repo=SqlAlchemyStatusLogRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    detail = await _load_detail(session, archive_id)
    return ok(_detail_out(detail).model_dump())


@router.get("/{archive_id}/preview")
async def preview_archive(
    archive_id: int,
    request: Request,
    actor: FilePreviewActor,
    session: DbSession,
    storage: StorageDep,
    converter: OfdConverterDep,
) -> StreamingResponse:
    stream = await file_access_service.preview_archive(
        session,
        archive_id=archive_id,
        actor=actor,
        archive_repo=SqlAlchemyArchiveRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        storage=storage,
        converter=converter,
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return _stream_response(stream, storage, "inline")


@router.get("/{archive_id}/download")
async def download_archive(
    archive_id: int,
    request: Request,
    actor: FileDownloadActor,
    session: DbSession,
    storage: StorageDep,
) -> StreamingResponse:
    stream = await file_access_service.download_archive(
        session,
        archive_id=archive_id,
        actor=actor,
        archive_repo=SqlAlchemyArchiveRepository(session),
        audit_repo=SqlAlchemyAuditRepository(session),
        ip_address=_client_ip(request),
        request_id=_request_id(request),
    )
    return _stream_response(stream, storage, "attachment")

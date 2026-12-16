"""合同档案访问接口：在线预览与原始文件下载（均需权限点并写审计）。"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.api.v1.deps import OfdConverterDep, StorageDep
from app.core.deps import Actor, DbSession, require_permission
from app.domain.enums import PermissionCode
from app.domain.storage import Storage
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.infrastructure.db.repositories.audit_repo import SqlAlchemyAuditRepository
from app.services import file_access_service
from app.services.file_access_service import FileStream

router = APIRouter(prefix="/archives", tags=["archives"])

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

"""文件访问应用服务：在线预览（含 OFD 转 PDF 与缓存）与原始文件下载。

预览规则（Spec 7.5）：
- PDF/JPG/PNG：经鉴权后流式返回原始对象（media_type 用规范 MIME）；
- OFD：若已有缓存对象（preview_object_key 且对象存在）直接返回缓存 PDF；
  否则下载原件到临时文件 → 转换器转 PDF（信号量与线程池在转换器实现内）→
  成功则上传 `previews/{sha256}.pdf` 并更新档案的 preview_object_key 后提交；
  转换异常/空结果/非 `%PDF-` 开头 → 不写缓存、记 WARNING、写失败审计并返回 422 OFD_PREVIEW_FAILED；
- 预览与下载均写审计（预览在开始流式响应前提交），不在此层直接返回文件字节。
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

import anyio
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import Actor
from app.domain.entities import ContractArchive
from app.domain.enums import AuditAction, AuditResourceType, AuditResult
from app.domain.errors import DomainError, ErrorCode
from app.domain.ofd import OFD_PREVIEW_FAILED, OfdConverter, OfdConverterError
from app.domain.repositories import ArchiveRepository, AuditRepository
from app.domain.storage import Storage

DEFAULT_CHUNK_SIZE = 65536


@dataclass(frozen=True, slots=True)
class FileStream:
    object_key: str
    media_type: str
    filename: str
    chunk_size: int = DEFAULT_CHUNK_SIZE


def _preview_media_type(archive: ContractArchive) -> str:
    if archive.file_ext == "pdf":
        return "application/pdf"
    if archive.file_ext in {"jpg", "jpeg"}:
        return "image/jpeg"
    if archive.file_ext == "png":
        return "image/png"
    return archive.mime_type


def _make_temp_path(suffix: str) -> Path:
    fd, raw_path = tempfile.mkstemp(prefix="ica-ofd-", suffix=suffix)
    os.close(fd)
    return Path(raw_path)


async def get_preview_cached(*, archive: ContractArchive, storage: Storage) -> str | None:
    """返回已存在的 OFD 预览 PDF 缓存对象键；未缓存或缓存对象丢失返回 None。"""
    preview_key = archive.preview_object_key
    if preview_key and await storage.object_exists(preview_key):
        return preview_key
    return None


async def _record_preview_audit(
    audit_repo: AuditRepository,
    *,
    actor: Actor,
    archive_id: int,
    file_format: str,
    converted: bool,
    result: AuditResult,
    ip_address: str | None,
    request_id: str | None,
) -> None:
    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.FILE_PREVIEW,
        resource_type=AuditResourceType.FILE,
        resource_id=str(archive_id),
        result=result,
        detail={
            "archive_id": archive_id,
            "format": file_format,
            "converted": converted,
        },
        ip_address=ip_address,
        request_id=request_id,
    )


async def preview_archive(
    session: AsyncSession,
    *,
    archive_id: int,
    actor: Actor,
    archive_repo: ArchiveRepository,
    audit_repo: AuditRepository,
    storage: Storage,
    converter: OfdConverter,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> FileStream:
    archive = await archive_repo.get_by_id(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")

    if archive.file_ext != "ofd":
        await _record_preview_audit(
            audit_repo,
            actor=actor,
            archive_id=archive.id,
            file_format=archive.file_ext,
            converted=False,
            result=AuditResult.SUCCESS,
            ip_address=ip_address,
            request_id=request_id,
        )
        await session.commit()
        return FileStream(
            object_key=archive.object_key,
            media_type=_preview_media_type(archive),
            filename=archive.original_filename,
        )

    cached_key = await get_preview_cached(archive=archive, storage=storage)
    if cached_key is not None:
        await _record_preview_audit(
            audit_repo,
            actor=actor,
            archive_id=archive.id,
            file_format="ofd",
            converted=False,
            result=AuditResult.SUCCESS,
            ip_address=ip_address,
            request_id=request_id,
        )
        await session.commit()
        return FileStream(
            object_key=cached_key,
            media_type="application/pdf",
            filename=archive.original_filename,
        )

    src_path = _make_temp_path(".ofd")
    dst_path = _make_temp_path(".pdf")
    try:
        # 原件下载失败属于基础设施错误（InfrastructureError 向上抛出 → 500）
        await storage.download_to_file(archive.object_key, src_path)

        try:
            pdf_result = await converter.to_pdf(src_path)
            if (
                not isinstance(pdf_result, (bytes, bytearray))
                or not pdf_result
                or not bytes(pdf_result).startswith(b"%PDF-")
            ):
                raise OfdConverterError("转换结果不是有效 PDF")
        except Exception as exc:
            logger.warning(
                "OFD 预览转换失败 archive_id={} error={}",
                archive.id,
                type(exc).__name__,
            )
            await _record_preview_audit(
                audit_repo,
                actor=actor,
                archive_id=archive.id,
                file_format="ofd",
                converted=False,
                result=AuditResult.FAILURE,
                ip_address=ip_address,
                request_id=request_id,
            )
            await session.commit()
            raise DomainError(
                OFD_PREVIEW_FAILED, "OFD 预览转换失败，请下载原文件查看"
            ) from exc

        pdf_bytes = bytes(pdf_result)
        await anyio.to_thread.run_sync(dst_path.write_bytes, pdf_bytes)
        preview_key = f"previews/{archive.sha256}.pdf"
        await storage.upload_file(preview_key, dst_path, "application/pdf")
        await archive_repo.update(replace(archive, preview_object_key=preview_key))
        await _record_preview_audit(
            audit_repo,
            actor=actor,
            archive_id=archive.id,
            file_format="ofd",
            converted=True,
            result=AuditResult.SUCCESS,
            ip_address=ip_address,
            request_id=request_id,
        )
        await session.commit()
        return FileStream(
            object_key=preview_key,
            media_type="application/pdf",
            filename=archive.original_filename,
        )
    finally:
        src_path.unlink(missing_ok=True)
        dst_path.unlink(missing_ok=True)


async def download_archive(
    session: AsyncSession,
    *,
    archive_id: int,
    actor: Actor,
    archive_repo: ArchiveRepository,
    audit_repo: AuditRepository,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> FileStream:
    archive = await archive_repo.get_by_id(archive_id)
    if archive is None:
        raise DomainError(ErrorCode.NOT_FOUND, "合同档案不存在")

    await audit_repo.record(
        user_id=actor.id,
        username=actor.username,
        action=AuditAction.FILE_DOWNLOAD,
        resource_type=AuditResourceType.FILE,
        resource_id=str(archive_id),
        result=AuditResult.SUCCESS,
        detail={"archive_id": archive_id, "format": archive.file_ext},
        ip_address=ip_address,
        request_id=request_id,
    )
    await session.commit()
    return FileStream(
        object_key=archive.object_key,
        media_type=archive.mime_type,
        filename=archive.original_filename,
    )

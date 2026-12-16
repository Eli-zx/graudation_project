"""预览/下载应用服务单元测试（Fake 仓储/存储/转换器，不触达 IO）。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from app.api.v1.archives import _content_disposition
from app.core.deps import Actor
from app.domain.entities import ContractArchive
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    AuditResult,
    FileCategory,
)
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.domain.ofd import OfdConverterError
from app.infrastructure.db.base import utcnow
from app.services import file_access_service
from tests.fakes import (
    FakeSession,
    FakeStorage,
    InMemoryArchiveRepository,
    InMemoryAuditRepository,
)

RESULT_PDF = b"%PDF-1.4\nconverted content\n%%EOF\n"
MIME_BY_EXT = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "ofd": "application/ofd",
}


class FakeConverter:
    def __init__(
        self, result: bytes = RESULT_PDF, error: Exception | None = None
    ) -> None:
        self.result = result
        self.error = error
        self.calls = 0

    async def to_pdf(self, src_path: Path) -> bytes:
        self.calls += 1
        assert src_path.exists()  # 服务必须先把原件下载到临时文件
        if self.error is not None:
            raise self.error
        return self.result


def _actor() -> Actor:
    return Actor(
        id=9,
        username="reader",
        real_name="阅读者",
        permissions=frozenset({"archive:view", "file:preview", "file:download"}),
    )


async def _seed_archive(
    repo: InMemoryArchiveRepository,
    storage: FakeStorage | None,
    *,
    file_ext: str = "pdf",
    content: bytes | None = None,
    preview_object_key: str | None = None,
    sha256: str = "a" * 64,
) -> ContractArchive:
    data = content if content is not None else b"%PDF-1.4 sample"
    object_key = f"contracts/2026/01/{file_ext}-{len(repo._archives) + 1}"  # noqa: SLF001
    archive = await repo.create(
        policy_id=1,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename=f"file.{file_ext}",
        file_ext=file_ext,
        mime_type=MIME_BY_EXT[file_ext],
        file_size=len(data),
        sha256=sha256,
        object_key=object_key,
        status=ArchiveStatus.PENDING_ARCHIVE,
        registered_by=7,
        registered_at=utcnow(),
        remark=None,
    )
    if preview_object_key is not None:
        archive = await repo.update(replace(archive, preview_object_key=preview_object_key))
    if storage is not None:
        storage.objects[object_key] = (data, MIME_BY_EXT[file_ext])
    return archive


async def _preview(
    session: FakeSession,
    repo: InMemoryArchiveRepository,
    audit: InMemoryAuditRepository,
    storage: FakeStorage,
    converter: FakeConverter,
    archive_id: int,
):  # type: ignore[no-untyped-def]
    return await file_access_service.preview_archive(
        session,  # type: ignore[arg-type]
        archive_id=archive_id,
        actor=_actor(),
        archive_repo=repo,
        audit_repo=audit,
        storage=storage,
        converter=converter,
        ip_address="127.0.0.1",
        request_id="req-preview",
    )


async def test_preview_pdf_returns_original_stream_and_audits() -> None:
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(repo, storage, file_ext="pdf")

    stream = await _preview(session, repo, audit, storage, converter, archive.id)

    assert stream.object_key == archive.object_key
    assert stream.media_type == "application/pdf"
    assert stream.filename == "file.pdf"
    assert converter.calls == 0
    assert session.commits == 1
    log = audit.records[-1]
    assert log.action is AuditAction.FILE_PREVIEW
    assert log.result is AuditResult.SUCCESS
    assert log.resource_id == str(archive.id)
    assert log.detail == {
        "archive_id": archive.id,
        "format": "pdf",
        "converted": False,
    }


@pytest.mark.parametrize(
    ("file_ext", "expected_media_type"),
    [("png", "image/png"), ("jpg", "image/jpeg"), ("jpeg", "image/jpeg")],
)
async def test_preview_images_use_canonical_media_type(
    file_ext: str, expected_media_type: str
) -> None:
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(repo, storage, file_ext=file_ext, content=b"img-bytes")

    stream = await _preview(session, repo, audit, storage, converter, archive.id)

    assert stream.object_key == archive.object_key
    assert stream.media_type == expected_media_type
    assert converter.calls == 0


async def test_preview_ofd_converts_uploads_cache_and_updates_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(
        repo, storage, file_ext="ofd", content=b"PK\x03\x04ofd-bytes", sha256="f" * 64
    )

    stream = await _preview(session, repo, audit, storage, converter, archive.id)

    preview_key = f"previews/{'f' * 64}.pdf"
    assert converter.calls == 1
    assert stream.object_key == preview_key
    assert stream.media_type == "application/pdf"
    assert stream.filename == "file.ofd"
    assert storage.objects[preview_key][0] == RESULT_PDF
    assert storage.objects[preview_key][1] == "application/pdf"
    updated = await repo.get_by_id(archive.id)
    assert updated is not None and updated.preview_object_key == preview_key
    assert session.commits == 1
    log = audit.records[-1]
    assert log.action is AuditAction.FILE_PREVIEW
    assert log.result is AuditResult.SUCCESS
    assert log.detail == {"archive_id": archive.id, "format": "ofd", "converted": True}
    assert list(tmp_path.iterdir()) == []


async def test_preview_ofd_second_request_hits_cache_without_conversion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(
        repo, storage, file_ext="ofd", content=b"PK\x03\x04ofd-bytes", sha256="e" * 64
    )

    first = await _preview(session, repo, audit, storage, converter, archive.id)
    second = await _preview(session, repo, audit, storage, converter, archive.id)

    assert converter.calls == 1
    assert first.object_key == second.object_key == f"previews/{'e' * 64}.pdf"
    assert session.commits == 2
    preview_logs = [
        log for log in audit.records if log.action is AuditAction.FILE_PREVIEW
    ]
    assert len(preview_logs) == 2
    assert preview_logs[0].detail == {
        "archive_id": archive.id,
        "format": "ofd",
        "converted": True,
    }
    assert preview_logs[1].detail == {
        "archive_id": archive.id,
        "format": "ofd",
        "converted": False,
    }
    assert list(tmp_path.iterdir()) == []


async def test_preview_ofd_reconverts_when_cache_object_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(
        repo, storage, file_ext="ofd", content=b"PK\x03\x04ofd-bytes", sha256="d" * 64
    )

    first = await _preview(session, repo, audit, storage, converter, archive.id)
    del storage.objects[first.object_key]  # 模拟缓存对象丢失
    second = await _preview(session, repo, audit, storage, converter, archive.id)

    assert converter.calls == 2
    assert second.object_key == first.object_key
    assert second.object_key in storage.objects
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "converter",
    [
        FakeConverter(error=OfdConverterError("bad ofd")),
        FakeConverter(error=RuntimeError("unexpected")),
        FakeConverter(result=b""),
        FakeConverter(result=b"not a pdf"),
    ],
)
async def test_preview_ofd_conversion_failure_returns_ofd_preview_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    converter: FakeConverter,
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    archive = await _seed_archive(
        repo, storage, file_ext="ofd", content=b"PK\x03\x04ofd-bytes", sha256="c" * 64
    )

    with pytest.raises(DomainError) as exc_info:
        await _preview(session, repo, audit, storage, converter, archive.id)

    assert exc_info.value.code == ErrorCode.OFD_PREVIEW_FAILED
    assert exc_info.value.http_status == 422
    assert not any(key.startswith("previews/") for key in storage.objects)
    unchanged = await repo.get_by_id(archive.id)
    assert unchanged is not None and unchanged.preview_object_key is None
    assert session.commits == 1
    log = audit.records[-1]
    assert log.action is AuditAction.FILE_PREVIEW
    assert log.result is AuditResult.FAILURE
    assert log.detail == {"archive_id": archive.id, "format": "ofd", "converted": False}
    assert list(tmp_path.iterdir()) == []


async def test_preview_storage_download_failure_not_masked_as_ofd_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(
        repo, storage, file_ext="ofd", content=b"PK\x03\x04ofd-bytes", sha256="b" * 64
    )
    del storage.objects[archive.object_key]  # 原件缺失

    with pytest.raises(InfrastructureError):
        await _preview(session, repo, audit, storage, converter, archive.id)

    assert converter.calls == 0
    assert audit.records == []
    assert session.commits == 0
    assert list(tmp_path.iterdir()) == []


async def test_preview_missing_archive_raises_not_found() -> None:
    session = FakeSession()
    converter = FakeConverter()

    with pytest.raises(DomainError) as exc_info:
        await _preview(
            session,
            InMemoryArchiveRepository(),
            InMemoryAuditRepository(),
            FakeStorage(),
            converter,
            999999,
        )

    assert exc_info.value.code == ErrorCode.NOT_FOUND
    assert converter.calls == 0


async def test_get_preview_cached_only_when_object_exists() -> None:
    repo = InMemoryArchiveRepository()
    storage = FakeStorage()
    archive = await _seed_archive(
        repo, None, file_ext="ofd", preview_object_key="previews/cached.pdf"
    )

    assert (
        await file_access_service.get_preview_cached(archive=archive, storage=storage)
        is None
    )
    storage.objects["previews/cached.pdf"] = (RESULT_PDF, "application/pdf")
    assert (
        await file_access_service.get_preview_cached(archive=archive, storage=storage)
        == "previews/cached.pdf"
    )


async def test_download_returns_original_object_and_audits() -> None:
    session = FakeSession()
    repo = InMemoryArchiveRepository()
    audit = InMemoryAuditRepository()
    storage = FakeStorage()
    converter = FakeConverter()
    archive = await _seed_archive(repo, storage, file_ext="ofd")

    stream = await file_access_service.download_archive(
        session,  # type: ignore[arg-type]
        archive_id=archive.id,
        actor=_actor(),
        archive_repo=repo,
        audit_repo=audit,
        ip_address="127.0.0.1",
        request_id="req-download",
    )

    assert stream.object_key == archive.object_key
    assert stream.media_type == "application/ofd"
    assert stream.filename == "file.ofd"
    assert converter.calls == 0
    assert session.commits == 1
    log = audit.records[-1]
    assert log.action is AuditAction.FILE_DOWNLOAD
    assert log.result is AuditResult.SUCCESS
    assert log.detail == {"archive_id": archive.id, "format": "ofd"}


async def test_download_missing_archive_raises_not_found() -> None:
    session = FakeSession()
    audit = InMemoryAuditRepository()

    with pytest.raises(DomainError) as exc_info:
        await file_access_service.download_archive(
            session,  # type: ignore[arg-type]
            archive_id=999999,
            actor=_actor(),
            archive_repo=InMemoryArchiveRepository(),
            audit_repo=audit,
        )

    assert exc_info.value.code == ErrorCode.NOT_FOUND
    assert audit.records == []
    assert session.commits == 0


def test_content_disposition_rfc5987_encoding() -> None:
    assert _content_disposition("inline", "合同 1.pdf", "pdf") == (
        "inline; filename=\"preview.pdf\"; filename*=UTF-8''%E5%90%88%E5%90%8C%201.pdf"
    )
    assert _content_disposition("attachment", "a.pdf", "pdf") == (
        "attachment; filename=\"download.pdf\"; filename*=UTF-8''a.pdf"
    )

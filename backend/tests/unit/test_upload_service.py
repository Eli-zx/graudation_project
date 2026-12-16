"""多文件上传流水线单元测试：成功入库/日志/审计、校验失败、上传补偿、DB 补偿与临时文件清理。"""

from __future__ import annotations

import hashlib
import io
import tempfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.core.deps import Actor
from app.domain.entities import ContractArchive
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    FileCategory,
    IdType,
    StatusAction,
)
from app.domain.errors import DomainError, ErrorCode, InfrastructureError
from app.services import archive_service
from app.services.archive_service import ArchiveUploadSpec
from tests.fakes import (
    FakeSession,
    FakeStorage,
    InMemoryArchiveRepository,
    InMemoryAuditRepository,
    InMemoryCustomerRepository,
    InMemoryInsuranceProductRepository,
    InMemoryPolicyRepository,
    InMemoryStatusLogRepository,
)

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
MAX_BYTES = 2 * 1024 * 1024


class FakeUpload:
    def __init__(
        self,
        data: bytes,
        filename: str = "contract.pdf",
        content_type: str | None = "application/pdf",
    ) -> None:
        self._buffer = io.BytesIO(data)
        self.filename = filename
        self.content_type = content_type

    async def read(self, size: int = -1) -> bytes:
        return self._buffer.read(size)


def _ofd_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("OFD.xml", b"<ofd/>")
    return buffer.getvalue()


class _Repos:
    def __init__(self) -> None:
        self.product = InMemoryInsuranceProductRepository()
        self.customer = InMemoryCustomerRepository()
        self.policy = InMemoryPolicyRepository()
        self.archive = InMemoryArchiveRepository()
        self.status_log = InMemoryStatusLogRepository()
        self.audit = InMemoryAuditRepository()


def _actor() -> Actor:
    return Actor(
        id=7,
        username="biz",
        real_name="业务员",
        permissions=frozenset({"archive:create"}),
    )


def _spec(
    name: str = "主合同",
    category: FileCategory = FileCategory.MAIN_CONTRACT,
    remark: str | None = None,
) -> ArchiveUploadSpec:
    return ArchiveUploadSpec(contract_name=name, category=category, remark=remark)


async def _seed_policy(repos: _Repos) -> int:
    product = await repos.product.create(code="TERM_LIFE", name="定期寿险")
    holder = await repos.customer.create(
        name="张三",
        id_type=IdType.ID_CARD,
        id_number_encrypted="enc",
        id_number_hash="h" * 64,
        id_number_masked="张*三",
        phone=None,
        created_by=7,
    )
    policy = await repos.policy.create(
        policy_number="P-0001",
        product_id=product.id,
        policyholder_id=holder.id,
        insured_id=holder.id,
        effective_date=date(2026, 1, 1),
        expiry_date=date(2027, 1, 1),
        remark=None,
        created_by=7,
    )
    return policy.id


async def _call(
    session: Any,
    repos: _Repos,
    storage: FakeStorage,
    policy_id: int,
    specs: list[ArchiveUploadSpec],
    uploads: list[FakeUpload],
    max_bytes: int = MAX_BYTES,
) -> list[ContractArchive]:
    return await archive_service.upload_archives(
        session,
        policy_id=policy_id,
        specs=specs,
        uploads=uploads,
        actor=_actor(),
        policy_repo=repos.policy,
        archive_repo=repos.archive,
        status_log_repo=repos.status_log,
        audit_repo=repos.audit,
        storage=storage,
        max_bytes=max_bytes,
        ip_address="127.0.0.1",
        request_id="req-upload",
    )


@pytest.fixture
def isolated_tempdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


async def test_upload_success_creates_archives_logs_and_audits(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    pdf = PDF_BYTES
    png = PNG_BYTES + b"png-tail"
    archives = await _call(
        session,
        repos,
        storage,
        policy_id,
        [
            _spec("主合同", FileCategory.MAIN_CONTRACT, "首份"),
            _spec("扫描件", FileCategory.IMAGE),
        ],
        [
            FakeUpload(pdf, filename="main.pdf", content_type="application/pdf"),
            FakeUpload(png, filename="scan.png", content_type="image/png"),
        ],
    )

    assert len(archives) == 2
    first, second = archives
    assert first.policy_id == policy_id
    assert first.contract_name == "主合同"
    assert first.category is FileCategory.MAIN_CONTRACT
    assert first.original_filename == "main.pdf"
    assert first.file_ext == "pdf"
    assert first.mime_type == "application/pdf"
    assert first.file_size == len(pdf)
    assert first.sha256 == hashlib.sha256(pdf).hexdigest()
    assert first.status is ArchiveStatus.PENDING_ARCHIVE
    assert first.registered_by == 7
    assert first.archived_at is None
    assert first.preview_object_key is None
    assert first.remark == "首份"
    assert first.object_key.startswith("contracts/")
    assert first.object_key != second.object_key
    assert "main.pdf" not in first.object_key
    assert second.file_ext == "png"
    assert second.category is FileCategory.IMAGE
    assert second.sha256 == hashlib.sha256(png).hexdigest()

    # 对象存储内容与 MIME 正确
    assert len(storage.objects) == 2
    assert storage.objects[first.object_key][0] == pdf
    assert storage.objects[first.object_key][1] == "application/pdf"
    assert storage.objects[second.object_key][0] == png
    assert storage.objects[second.object_key][1] == "image/png"

    # 状态流转初始记录
    first_logs = await repos.status_log.list_by_archive(first.id)
    assert len(first_logs) == 1
    assert first_logs[0].action is StatusAction.REGISTER
    assert first_logs[0].from_status is None
    assert first_logs[0].to_status is ArchiveStatus.PENDING_ARCHIVE
    assert first_logs[0].operator_id == 7
    assert first_logs[0].reason is None

    # 审计
    assert len(repos.audit.records) == 2
    log = repos.audit.records[0]
    assert log.action is AuditAction.ARCHIVE_UPLOAD
    assert log.user_id == 7
    assert log.resource_id == str(first.id)
    assert log.detail == {
        "policy_id": policy_id,
        "archive_id": first.id,
        "original_filename": "main.pdf",
        "file_size": len(pdf),
        "sha256_prefix": first.sha256[:12],
    }
    assert session.commits == 1
    assert list(isolated_tempdir.iterdir()) == []


async def test_upload_validation_failure_uploads_nothing_and_cleans_temp(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    with pytest.raises(DomainError) as exc_info:
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec("主合同"), _spec("伪造文件")],
            [
                FakeUpload(PDF_BYTES, filename="ok.pdf", content_type="application/pdf"),
                FakeUpload(PNG_BYTES, filename="fake.pdf", content_type="application/pdf"),
            ],
        )

    assert exc_info.value.code == ErrorCode.FILE_CONTENT_MISMATCH
    assert storage.upload_calls == []
    assert storage.objects == {}
    assert await repos.archive.list_by_policy(policy_id) == []
    assert repos.audit.records == []
    assert session.commits == 0
    assert list(isolated_tempdir.iterdir()) == []


async def test_upload_failure_compensates_previously_uploaded_objects(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    storage.fail_upload_on_call = 2
    policy_id = await _seed_policy(repos)

    with pytest.raises(InfrastructureError):
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec("文件一"), _spec("文件二")],
            [
                FakeUpload(PDF_BYTES, filename="a.pdf", content_type="application/pdf"),
                FakeUpload(PNG_BYTES, filename="b.png", content_type="image/png"),
            ],
        )

    assert len(storage.upload_calls) == 2
    assert storage.objects == {}
    assert storage.removed_keys == [storage.upload_calls[0]]
    assert await repos.archive.list_by_policy(policy_id) == []
    assert repos.audit.records == []
    assert session.commits == 0
    assert list(isolated_tempdir.iterdir()) == []


async def test_db_failure_compensates_all_uploaded_objects(
    isolated_tempdir: Path,
) -> None:
    class FlakyArchiveRepo(InMemoryArchiveRepository):
        def __init__(self) -> None:
            super().__init__()
            self.create_calls = 0

        async def create(self, **kwargs: Any) -> ContractArchive:
            self.create_calls += 1
            if self.create_calls == 2:
                raise RuntimeError("db insert failed")
            return await super().create(**kwargs)

    repos = _Repos()
    repos.archive = FlakyArchiveRepo()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    with pytest.raises(RuntimeError, match="db insert failed"):
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec("文件一"), _spec("文件二")],
            [
                FakeUpload(PDF_BYTES, filename="a.pdf", content_type="application/pdf"),
                FakeUpload(PNG_BYTES, filename="b.png", content_type="image/png"),
            ],
        )

    assert len(storage.objects) == 0
    assert sorted(storage.removed_keys) == sorted(storage.upload_calls)
    assert session.commits == 0
    assert list(isolated_tempdir.iterdir()) == []


async def test_commit_failure_compensates_all_uploaded_objects(
    isolated_tempdir: Path,
) -> None:
    class FailingCommitSession(FakeSession):
        async def commit(self) -> None:
            raise RuntimeError("commit failed")

    repos = _Repos()
    session = FailingCommitSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    with pytest.raises(RuntimeError, match="commit failed"):
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec("文件一")],
            [FakeUpload(PDF_BYTES, filename="a.pdf", content_type="application/pdf")],
        )

    assert storage.objects == {}
    assert len(storage.removed_keys) == 1
    assert list(isolated_tempdir.iterdir()) == []


async def test_compensation_continues_when_remove_fails(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    storage.fail_upload_on_call = 3
    storage.fail_remove = True
    policy_id = await _seed_policy(repos)

    with pytest.raises(InfrastructureError):
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec("一"), _spec("二"), _spec("三")],
            [
                FakeUpload(PDF_BYTES, filename="a.pdf", content_type="application/pdf"),
                FakeUpload(PDF_BYTES, filename="b.pdf", content_type="application/pdf"),
                FakeUpload(PDF_BYTES, filename="c.pdf", content_type="application/pdf"),
            ],
        )

    # 删除失败不会掩盖原始上传异常，仍逆序尝试删除全部已上传对象（删除失败的对象仍残留在模拟存储中）
    assert storage.removed_keys == list(reversed(storage.upload_calls[:2]))
    assert len(storage.objects) == 2


@pytest.mark.parametrize(
    ("specs", "uploads", "expected_code", "expected_field"),
    [
        ([], [], ErrorCode.VALIDATION_ERROR, "files"),
        (
            [_spec()],
            [FakeUpload(PDF_BYTES), FakeUpload(PDF_BYTES)],
            ErrorCode.VALIDATION_ERROR,
            "metadata",
        ),
        ([_spec("   ")], [FakeUpload(PDF_BYTES)], ErrorCode.VALIDATION_ERROR, "metadata"),
        (
            [_spec("长备注", remark="x" * 501)],
            [FakeUpload(PDF_BYTES)],
            ErrorCode.VALIDATION_ERROR,
            "metadata",
        ),
        (
            [_spec()],
            [FakeUpload(b"hello", filename="evil.exe", content_type="application/octet-stream")],
            ErrorCode.FILE_TYPE_NOT_ALLOWED,
            "files",
        ),
        (
            [_spec()],
            [FakeUpload(b"", filename="empty.pdf", content_type="application/pdf")],
            ErrorCode.FILE_EMPTY,
            "files",
        ),
    ],
)
async def test_upload_validation_errors_before_upload(
    isolated_tempdir: Path,
    specs: list[ArchiveUploadSpec],
    uploads: list[FakeUpload],
    expected_code: ErrorCode,
    expected_field: str,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    with pytest.raises(DomainError) as exc_info:
        await _call(session, repos, storage, policy_id, specs, uploads)

    assert exc_info.value.code == expected_code
    if exc_info.value.errors:
        assert expected_field in {e["field"] for e in exc_info.value.errors}
    assert storage.upload_calls == []
    assert session.commits == 0
    assert list(isolated_tempdir.iterdir()) == []


async def test_upload_too_many_files_and_missing_policy(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)

    with pytest.raises(DomainError) as too_many:
        await _call(
            session,
            repos,
            storage,
            policy_id,
            [_spec(f"文件{i}") for i in range(11)],
            [FakeUpload(PDF_BYTES) for _ in range(11)],
        )
    assert too_many.value.code == ErrorCode.VALIDATION_ERROR
    assert too_many.value.errors
    assert too_many.value.errors[0]["field"] == "files"

    with pytest.raises(DomainError) as missing_policy:
        await _call(
            session,
            repos,
            storage,
            999999,
            [_spec()],
            [FakeUpload(PDF_BYTES)],
        )
    assert missing_policy.value.code == ErrorCode.NOT_FOUND
    assert storage.upload_calls == []


async def test_original_filename_sanitized_and_ofd_accepted(
    isolated_tempdir: Path,
) -> None:
    repos = _Repos()
    session = FakeSession()
    storage = FakeStorage()
    policy_id = await _seed_policy(repos)
    ofd = _ofd_bytes()

    archives = await _call(
        session,
        repos,
        storage,
        policy_id,
        [_spec("电子合同", FileCategory.MAIN_CONTRACT)],
        [
            FakeUpload(
                ofd,
                filename="../../evil/合同.ofd".replace("合同", "contract"),
                content_type="application/ofd",
            )
        ],
    )

    assert len(archives) == 1
    archive = archives[0]
    assert archive.original_filename == "contract.ofd"
    assert archive.file_ext == "ofd"
    assert archive.mime_type == "application/ofd"
    assert "evil" not in archive.object_key
    assert "contract.ofd" not in archive.object_key
    assert list(isolated_tempdir.iterdir()) == []

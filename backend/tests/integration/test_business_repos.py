"""业务仓储集成测试：客户、险种、保单、合同档案（含行锁）、状态流转记录。"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.domain.entities import Customer, InsuranceProduct
from app.domain.enums import (
    ArchiveStatus,
    FileCategory,
    IdType,
    ProductStatus,
    StatusAction,
    UserStatus,
)
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.infrastructure.db.repositories.archive_repo import SqlAlchemyArchiveRepository
from app.infrastructure.db.repositories.customer_repo import SqlAlchemyCustomerRepository
from app.infrastructure.db.repositories.policy_repo import SqlAlchemyPolicyRepository
from app.infrastructure.db.repositories.product_repo import (
    SqlAlchemyInsuranceProductRepository,
)
from app.infrastructure.db.repositories.status_log_repo import (
    SqlAlchemyStatusLogRepository,
)
from app.infrastructure.db.repositories.user_repo import SqlAlchemyUserRepository


async def _seed_user(session: AsyncSession) -> int:
    user = await SqlAlchemyUserRepository(session).create(
        username="operator",
        password_hash="hash",
        real_name="操作员",
        phone=None,
        status=UserStatus.ACTIVE,
        must_change_password=False,
    )
    return user.id


async def _seed_customer(
    session: AsyncSession,
    *,
    created_by: int,
    name: str = "张三",
    id_number_hash: str = "a" * 64,
    id_type: IdType = IdType.ID_CARD,
    phone: str | None = "13800000000",
) -> Customer:
    return await SqlAlchemyCustomerRepository(session).create(
        name=name,
        id_type=id_type,
        id_number_encrypted=f"enc-{id_number_hash[:8]}",
        id_number_hash=id_number_hash,
        id_number_masked=f"{name[0]}**",
        phone=phone,
        created_by=created_by,
    )


async def _seed_policy_context(
    session: AsyncSession,
) -> tuple[int, InsuranceProduct, Customer, Customer, int]:
    operator_id = await _seed_user(session)
    product = await SqlAlchemyInsuranceProductRepository(session).create(
        code="TERM_LIFE", name="定期寿险"
    )
    holder = await _seed_customer(
        session, created_by=operator_id, name="张三", id_number_hash="a" * 64
    )
    insured = await _seed_customer(
        session, created_by=operator_id, name="李四", id_number_hash="b" * 64
    )
    policy = await SqlAlchemyPolicyRepository(session).create(
        policy_number="P-0001",
        product_id=product.id,
        policyholder_id=holder.id,
        insured_id=insured.id,
        effective_date=date(2026, 1, 1),
        expiry_date=date(2027, 1, 1),
        remark=None,
        created_by=operator_id,
    )
    return operator_id, product, holder, insured, policy.id


async def _create_archive(
    session: AsyncSession,
    *,
    policy_id: int,
    operator_id: int,
    registered_at: datetime,
    object_key: str,
    status: ArchiveStatus = ArchiveStatus.PENDING_ARCHIVE,
) -> int:
    archive = await SqlAlchemyArchiveRepository(session).create(
        policy_id=policy_id,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename="contract.pdf",
        file_ext="pdf",
        mime_type="application/pdf",
        file_size=1024,
        sha256="c" * 64,
        object_key=object_key,
        status=status,
        registered_by=operator_id,
        registered_at=registered_at,
        remark="备注",
    )
    return archive.id


async def test_customer_repo_create_find_identity_and_search(
    session: AsyncSession,
) -> None:
    operator_id = await _seed_user(session)
    repo = SqlAlchemyCustomerRepository(session)

    customer = await repo.create(
        name="张三",
        id_type=IdType.ID_CARD,
        id_number_encrypted="fernet-cipher",
        id_number_hash="a" * 64,
        id_number_masked="张*三",
        phone="13800000000",
        created_by=operator_id,
    )

    assert customer.id > 0
    assert customer.id_type is IdType.ID_CARD
    assert customer.id_number_encrypted == "fernet-cipher"
    assert customer.created_by == operator_id
    assert await repo.get_by_id(customer.id) == customer

    found = await repo.find_by_identity(IdType.ID_CARD, "a" * 64)
    assert found == customer
    assert await repo.find_by_identity(IdType.ID_CARD, "z" * 64) is None
    assert await repo.find_by_identity(IdType.PASSPORT, "a" * 64) is None

    await _seed_customer(
        session, created_by=operator_id, name="李四", id_number_hash="b" * 64
    )
    await _seed_customer(
        session, created_by=operator_id, name="张三丰", id_number_hash="c" * 64
    )
    await _seed_customer(
        session, created_by=operator_id, name="100%_特殊", id_number_hash="d" * 64
    )

    by_name = await repo.search(keyword="张")
    assert {c.name for c in by_name} == {"张三", "张三丰"}

    by_identity = await repo.search(id_type=IdType.ID_CARD, id_number_hash="c" * 64)
    assert [c.name for c in by_identity] == ["张三丰"]

    limited = await repo.search(keyword="张", limit=1)
    assert len(limited) == 1

    literal_wildcard = await repo.search(keyword="%")
    assert [c.name for c in literal_wildcard] == ["100%_特殊"]
    literal_underscore = await repo.search(keyword="_特")
    assert [c.name for c in literal_underscore] == ["100%_特殊"]

    assert await repo.search() == []


async def test_product_repo_crud_and_filters(session: AsyncSession) -> None:
    repo = SqlAlchemyInsuranceProductRepository(session)

    product = await repo.create(code="TERM_LIFE", name="定期寿险")
    assert product.status is ProductStatus.ACTIVE
    assert (await repo.get_by_id(product.id)) == product
    assert (await repo.get_by_code("TERM_LIFE")) == product
    assert (await repo.get_by_name("定期寿险")) == product
    assert [p.id for p in await repo.list()] == [product.id]

    disabled = await repo.update(replace(product, status=ProductStatus.DISABLED))
    assert disabled.status is ProductStatus.DISABLED
    assert await repo.list() == []
    assert [p.id for p in await repo.list(include_disabled=True)] == [product.id]
    assert (await repo.get_by_id(product.id)) == disabled

    ghost = replace(product, id=999999)
    with pytest.raises(DomainError) as exc_info:
        await repo.update(ghost)
    assert exc_info.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(IntegrityError):
        await repo.create(code="TERM_LIFE", name="重复编码险种")
    await session.rollback()


async def test_policy_repo_crud(session: AsyncSession) -> None:
    operator_id, product, holder, insured, policy_id = await _seed_policy_context(session)
    repo = SqlAlchemyPolicyRepository(session)
    policy = await repo.get_by_id(policy_id)
    assert policy is not None
    assert policy.policy_number == "P-0001"
    assert policy.product_id == product.id
    assert policy.policyholder_id == holder.id
    assert policy.insured_id == insured.id
    assert await repo.get_by_number("P-0001") == policy
    assert await repo.get_by_number("NOT-EXIST") is None

    updated = await repo.update(
        replace(
            policy,
            policy_number="SHOULD-NOT-CHANGE",
            remark="变更后的备注",
            expiry_date=date(2027, 6, 30),
        )
    )
    assert updated.remark == "变更后的备注"
    assert updated.expiry_date == date(2027, 6, 30)
    assert updated.policy_number == "P-0001"  # 保单编号不可变
    assert await repo.get_by_id(policy_id) == updated

    ghost = replace(policy, id=999999)
    with pytest.raises(DomainError) as exc_info:
        await repo.update(ghost)
    assert exc_info.value.code == ErrorCode.NOT_FOUND


async def test_policy_unique_number_and_date_check_constraints(
    session: AsyncSession,
) -> None:
    operator_id, product, holder, insured, _ = await _seed_policy_context(session)
    repo = SqlAlchemyPolicyRepository(session)
    await session.commit()

    with pytest.raises(IntegrityError):
        await repo.create(
            policy_number="P-0001",  # 重复保单编号
            product_id=product.id,
            policyholder_id=holder.id,
            insured_id=insured.id,
            effective_date=date(2026, 1, 1),
            expiry_date=date(2027, 1, 1),
            remark=None,
            created_by=operator_id,
        )
    await session.rollback()

    # MySQL 8 的 CHECK 约束违反抛 OperationalError(3819) 而非 IntegrityError
    with pytest.raises(OperationalError, match="3819"):
        await repo.create(
            policy_number="P-BAD-DATE",
            product_id=product.id,
            policyholder_id=holder.id,
            insured_id=insured.id,
            effective_date=date(2026, 5, 1),
            expiry_date=date(2026, 4, 30),  # 终止日早于生效日触发 CHECK
            remark=None,
            created_by=operator_id,
        )
    await session.rollback()


async def test_archive_repo_crud_list_and_exists(session: AsyncSession) -> None:
    operator_id, _, _, _, policy_id = await _seed_policy_context(session)
    repo = SqlAlchemyArchiveRepository(session)
    base = datetime(2026, 1, 1, 10, 0, 0)

    first = await repo.create(
        policy_id=policy_id,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename="main.pdf",
        file_ext="pdf",
        mime_type="application/pdf",
        file_size=2048,
        sha256="d" * 64,
        object_key="contracts/2026/01/a",
        registered_by=operator_id,
        registered_at=base,
        remark=None,
    )
    second = await repo.create(
        policy_id=policy_id,
        contract_name="批单",
        category=FileCategory.ENDORSEMENT,
        original_filename="endorsement.ofd",
        file_ext="ofd",
        mime_type="application/ofd",
        file_size=4096,
        sha256="e" * 64,
        object_key="contracts/2026/01/b",
        status=ArchiveStatus.PENDING_CORRECTION,
        registered_by=operator_id,
        registered_at=base + timedelta(hours=1),
        remark="批单备注",
    )

    assert first.status is ArchiveStatus.PENDING_ARCHIVE
    assert first.archived_at is None
    assert first.preview_object_key is None
    assert second.category is FileCategory.ENDORSEMENT
    assert (await repo.get_by_id(first.id)) == first

    by_policy = await repo.list_by_policy(policy_id)
    assert [a.id for a in by_policy] == [second.id, first.id]  # 登记时间倒序
    assert await repo.list_by_policy(policy_id + 12345) == []
    assert await repo.exists_archived_for_policy(policy_id) is False

    archived = await repo.update(
        replace(
            first,
            contract_name="主合同（已归档）",
            status=ArchiveStatus.ARCHIVED,
            archived_at=base + timedelta(hours=2),
            preview_object_key="previews/cc.pdf",
        )
    )
    assert archived.status is ArchiveStatus.ARCHIVED
    assert archived.archived_at == base + timedelta(hours=2)
    assert archived.preview_object_key == "previews/cc.pdf"
    assert archived.contract_name == "主合同（已归档）"
    assert await repo.exists_archived_for_policy(policy_id) is True

    ghost = replace(first, id=999999)
    with pytest.raises(DomainError) as exc_info:
        await repo.update(ghost)
    assert exc_info.value.code == ErrorCode.NOT_FOUND

    await repo.delete(second.id)
    assert await repo.get_by_id(second.id) is None
    assert [a.id for a in await repo.list_by_policy(policy_id)] == [first.id]

    await session.commit()
    with pytest.raises(IntegrityError):
        await repo.create(
            policy_id=policy_id,
            contract_name="重复对象键",
            category=FileCategory.ATTACHMENT,
            original_filename="x.pdf",
            file_ext="pdf",
            mime_type="application/pdf",
            file_size=1,
            sha256="f" * 64,
            object_key="contracts/2026/01/a",  # 与 first 重复
            registered_by=operator_id,
            registered_at=base,
            remark=None,
        )
    await session.rollback()


async def test_archive_get_for_update_blocks_concurrent_lock(
    session: AsyncSession, db_engine: AsyncEngine
) -> None:
    operator_id, _, _, _, policy_id = await _seed_policy_context(session)
    archive_id = await _create_archive(
        session,
        policy_id=policy_id,
        operator_id=operator_id,
        registered_at=utcnow(),
        object_key="contracts/2026/01/lock-target",
    )
    await session.commit()

    maker = async_sessionmaker(db_engine, expire_on_commit=False, class_=AsyncSession)
    async with maker() as session_a:
        locked_a = await SqlAlchemyArchiveRepository(session_a).get_for_update(archive_id)
        assert locked_a is not None
        async with maker() as session_b:
            task = asyncio.create_task(
                SqlAlchemyArchiveRepository(session_b).get_for_update(archive_id)
            )
            await asyncio.sleep(0.3)
            assert not task.done()  # 行锁被 session_a 持有，session_b 阻塞等待

            await session_a.commit()
            locked_b = await asyncio.wait_for(task, timeout=5)
            assert locked_b is not None
            assert locked_b.id == archive_id
            await session_b.rollback()


async def test_status_log_repo_create_list_and_delete(session: AsyncSession) -> None:
    operator_id, _, _, _, policy_id = await _seed_policy_context(session)
    archive_id = await _create_archive(
        session,
        policy_id=policy_id,
        operator_id=operator_id,
        registered_at=utcnow(),
        object_key="contracts/2026/01/status-log",
    )
    repo = SqlAlchemyStatusLogRepository(session)
    t0 = datetime(2026, 1, 2, 9, 0, 0)

    initial = await repo.create(
        archive_id=archive_id,
        from_status=None,
        to_status=ArchiveStatus.PENDING_ARCHIVE,
        action=StatusAction.REGISTER,
        reason=None,
        operator_id=operator_id,
        created_at=t0,
    )
    archived = await repo.create(
        archive_id=archive_id,
        from_status=ArchiveStatus.PENDING_ARCHIVE,
        to_status=ArchiveStatus.ARCHIVED,
        action=StatusAction.ARCHIVE,
        reason=None,
        operator_id=operator_id,
        created_at=t0 + timedelta(minutes=5),
    )
    returned = await repo.create(
        archive_id=archive_id,
        from_status=ArchiveStatus.ARCHIVED,
        to_status=ArchiveStatus.PENDING_ARCHIVE,
        action=StatusAction.RETURN_TO_PENDING,
        reason="材料有误",
        operator_id=operator_id,
        created_at=t0 + timedelta(minutes=10),
    )

    assert initial.from_status is None
    assert initial.action is StatusAction.REGISTER
    assert returned.from_status is ArchiveStatus.ARCHIVED
    assert returned.to_status is ArchiveStatus.PENDING_ARCHIVE
    assert returned.reason == "材料有误"

    logs = await repo.list_by_archive(archive_id)
    assert [log.id for log in logs] == [returned.id, archived.id, initial.id]
    assert await repo.list_by_archive(archive_id + 12345) == []

    await repo.delete_by_archive(archive_id)
    assert await repo.list_by_archive(archive_id) == []

    with pytest.raises(IntegrityError):
        await repo.create(
            archive_id=999999,
            from_status=None,
            to_status=ArchiveStatus.PENDING_ARCHIVE,
            action=StatusAction.REGISTER,
            reason=None,
            operator_id=operator_id,
            created_at=t0,
        )
    await session.rollback()

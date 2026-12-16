"""保单应用服务单元测试（Fake 仓储 + Fake 会话，不触达 IO）。"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

import pytest
from cryptography.fernet import Fernet

from app.core.deps import Actor
from app.core.security import FernetCipher, IdNumberHasher
from app.domain.entities import Customer, InsuranceProduct
from app.domain.enums import (
    ArchiveStatus,
    AuditAction,
    FileCategory,
    IdType,
    ProductStatus,
)
from app.domain.errors import DomainError, ErrorCode
from app.infrastructure.db.base import utcnow
from app.services import policy_service
from app.services.policy_service import CustomerInput
from tests.fakes import (
    FakeSession,
    InMemoryArchiveRepository,
    InMemoryAuditRepository,
    InMemoryCustomerRepository,
    InMemoryInsuranceProductRepository,
    InMemoryPolicyRepository,
)

HASHER = IdNumberHasher("unit-test-id-hash-secret-0123456789")
CIPHER = FernetCipher(Fernet.generate_key().decode())


def _actor() -> Actor:
    return Actor(
        id=7,
        username="biz",
        real_name="业务员",
        permissions=frozenset({"archive:create", "archive:update", "archive:view"}),
    )


class _Repos:
    def __init__(self) -> None:
        self.product = InMemoryInsuranceProductRepository()
        self.customer = InMemoryCustomerRepository()
        self.policy = InMemoryPolicyRepository()
        self.archive = InMemoryArchiveRepository()
        self.audit = InMemoryAuditRepository()


async def _seed_product(
    repos: _Repos, code: str = "TERM_LIFE", name: str = "定期寿险"
) -> InsuranceProduct:
    return await repos.product.create(code=code, name=name)


async def _seed_customer(repos: _Repos, *, name: str, id_hash: str) -> Customer:
    return await repos.customer.create(
        name=name,
        id_type=IdType.ID_CARD,
        id_number_encrypted="cipher",
        id_number_hash=id_hash,
        id_number_masked=f"{name[0]}**",
        phone=None,
        created_by=7,
    )


async def _register(
    session: FakeSession,
    repos: _Repos,
    *,
    policy_number: str = "P-0001",
    product_id: int,
    policyholder: CustomerInput,
    insured: CustomerInput,
    effective_date: date = date(2026, 1, 1),
    expiry_date: date = date(2027, 1, 1),
    remark: str | None = None,
    cipher: FernetCipher = CIPHER,
):  # type: ignore[no-untyped-def]
    return await policy_service.register_policy(
        session,  # type: ignore[arg-type]
        policy_repo=repos.policy,
        product_repo=repos.product,
        customer_repo=repos.customer,
        audit_repo=repos.audit,
        actor=_actor(),
        policy_number=policy_number,
        product_id=product_id,
        effective_date=effective_date,
        expiry_date=expiry_date,
        remark=remark,
        policyholder=policyholder,
        insured=insured,
        cipher=cipher,
        hasher=HASHER,
    )


async def _register_existing(repos: _Repos, session: FakeSession | None = None):  # type: ignore[no-untyped-def]
    session = session or FakeSession()
    product = await _seed_product(repos)
    holder = await _seed_customer(repos, name="张三", id_hash="h" * 64)
    insured = await _seed_customer(repos, name="李四", id_hash="i" * 64)
    detail = await _register(
        session,
        repos,
        product_id=product.id,
        policyholder=CustomerInput(customer_id=holder.id),
        insured=CustomerInput(customer_id=insured.id),
    )
    return session, product, holder, insured, detail


async def test_register_policy_with_existing_customers() -> None:
    repos = _Repos()
    session, product, holder, insured, detail = await _register_existing(repos)

    assert detail.policy.policy_number == "P-0001"
    assert detail.policy.product_id == product.id
    assert detail.policy.policyholder_id == holder.id
    assert detail.policy.insured_id == insured.id
    assert detail.policy.created_by == 7
    assert detail.product == product
    assert detail.policyholder == holder
    assert detail.insured == insured
    assert detail.archives == ()
    assert await repos.policy.get_by_number("P-0001") == detail.policy
    assert session.commits == 1
    log = repos.audit.records[-1]
    assert log.action is AuditAction.POLICY_REGISTER
    assert log.detail == {"policy_number": "P-0001", "product_id": product.id}


async def test_register_policy_new_customers_encrypts_masks_and_reuses() -> None:
    repos = _Repos()
    session = FakeSession()
    product = await _seed_product(repos)
    cipher = FernetCipher(Fernet.generate_key().decode())

    detail = await _register(
        session,
        repos,
        product_id=product.id,
        policyholder=CustomerInput(
            name=" 张三 ",
            id_type=IdType.ID_CARD,
            id_number="36010219900101123x",
            phone="13800138000",
        ),
        insured=CustomerInput(
            name="同一人",
            id_type=IdType.ID_CARD,
            id_number="36010219900101123X",
            phone=None,
        ),
        cipher=cipher,
    )

    # 投保人与被保险人证件号相同（大小写/空白规范化后）→ 复用同一客户
    assert detail.policyholder.id == detail.insured.id
    assert len(repos.customer._customers) == 1  # noqa: SLF001
    stored = detail.policyholder
    assert stored.name == "张三"  # 先创建者信息保留
    assert stored.phone == "13800138000"
    assert stored.id_number_encrypted != "36010219900101123X"
    assert cipher.decrypt(stored.id_number_encrypted) == "36010219900101123X"
    assert stored.id_number_hash == HASHER.hash("36010219900101123X")
    assert stored.id_number_masked == "360***********123X"

    # 第二份保单再次内联同一证件号：复用客户且不覆盖已有姓名/电话
    second = await _register(
        session,
        repos,
        policy_number="P-0002",
        product_id=product.id,
        policyholder=CustomerInput(
            name="改名尝试",
            id_type=IdType.ID_CARD,
            id_number="36010219900101123X",
            phone="13900000000",
        ),
        insured=CustomerInput(customer_id=stored.id),
        cipher=cipher,
    )
    assert second.policyholder.id == stored.id
    assert second.policyholder.name == "张三"
    assert second.policyholder.phone == "13800138000"
    assert len(repos.customer._customers) == 1  # noqa: SLF001


async def test_register_policy_validation_errors() -> None:
    repos = _Repos()
    session = FakeSession()
    product = await _seed_product(repos)
    holder = await _seed_customer(repos, name="张三", id_hash="h" * 64)
    existing = CustomerInput(customer_id=holder.id)

    with pytest.raises(DomainError) as bad_number:
        await _register(
            session, repos, policy_number="ab", product_id=product.id,
            policyholder=existing, insured=existing,
        )
    assert bad_number.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_number.value.errors == [
        {"field": "policy_number", "message": "保单编号须为 4~50 位字母、数字、下划线或连字符"}
    ]

    with pytest.raises(DomainError) as bad_dates:
        await _register(
            session, repos, product_id=product.id, policyholder=existing, insured=existing,
            effective_date=date(2026, 5, 1), expiry_date=date(2026, 4, 30),
        )
    assert bad_dates.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_dates.value.errors
    assert bad_dates.value.errors[0]["field"] == "expiry_date"

    with pytest.raises(DomainError) as missing_product:
        await _register(
            session, repos, product_id=999, policyholder=existing, insured=existing
        )
    assert missing_product.value.code == ErrorCode.NOT_FOUND

    disabled_product = await repos.product.update(
        replace(product, status=ProductStatus.DISABLED)
    )
    with pytest.raises(DomainError) as inactive:
        await _register(
            session, repos, product_id=disabled_product.id,
            policyholder=existing, insured=existing,
        )
    assert inactive.value.code == ErrorCode.VALIDATION_ERROR
    assert inactive.value.errors
    assert inactive.value.errors[0]["field"] == "product_id"

    active_product = await repos.product.update(
        replace(product, status=ProductStatus.ACTIVE)
    )
    with pytest.raises(DomainError) as missing_customer:
        await _register(
            session, repos, product_id=active_product.id,
            policyholder=CustomerInput(customer_id=999), insured=existing,
        )
    assert missing_customer.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(DomainError) as incomplete:
        await _register(
            session, repos, product_id=active_product.id,
            policyholder=CustomerInput(name="只有姓名"), insured=existing,
        )
    assert incomplete.value.code == ErrorCode.VALIDATION_ERROR
    assert incomplete.value.errors
    assert incomplete.value.errors[0]["field"] == "policyholder"

    with pytest.raises(DomainError) as bad_id:
        await _register(
            session, repos, product_id=active_product.id,
            policyholder=CustomerInput(
                name="王五", id_type=IdType.ID_CARD, id_number="12345"
            ),
            insured=existing,
        )
    assert bad_id.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_id.value.errors
    assert bad_id.value.errors[0]["field"] == "id_number"

    with pytest.raises(DomainError) as bad_phone:
        await _register(
            session, repos, product_id=active_product.id,
            policyholder=CustomerInput(
                name="王五",
                id_type=IdType.ID_CARD,
                id_number="360102199001011234",
                phone="abc",
            ),
            insured=existing,
        )
    assert bad_phone.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_phone.value.errors
    assert bad_phone.value.errors[0]["field"] == "phone"
    assert session.commits == 0


async def test_register_policy_duplicate_number_rejected_before_creating_customers() -> None:
    repos = _Repos()
    session, product, holder, _, _ = await _register_existing(repos)
    before_customers = len(repos.customer._customers)  # noqa: SLF001

    with pytest.raises(DomainError) as exc_info:
        await _register(
            session,
            repos,
            product_id=product.id,
            policyholder=CustomerInput(
                name="新客户",
                id_type=IdType.ID_CARD,
                id_number="110101199001011234",
            ),
            insured=CustomerInput(customer_id=holder.id),
        )

    assert exc_info.value.code == ErrorCode.POLICY_NUMBER_EXISTS
    assert len(repos.customer._customers) == before_customers  # noqa: SLF001
    assert session.commits == 1  # 仅首次登记提交


async def test_register_policy_unique_conflict_in_savepoint_mapped() -> None:
    repos = _Repos()
    session = FakeSession()
    product = await _seed_product(repos)
    holder = await _seed_customer(repos, name="张三", id_hash="h" * 64)
    repos.policy.raise_integrity_on_create = True

    with pytest.raises(DomainError) as exc_info:
        await _register(
            session,
            repos,
            product_id=product.id,
            policyholder=CustomerInput(customer_id=holder.id),
            insured=CustomerInput(customer_id=holder.id),
        )

    assert exc_info.value.code == ErrorCode.POLICY_NUMBER_EXISTS
    assert session.savepoints == 1
    assert session.commits == 0
    assert repos.audit.records == []


async def test_get_and_lookup_policy_detail() -> None:
    repos = _Repos()
    _, product, holder, insured, detail = await _register_existing(repos)
    archive = await repos.archive.create(
        policy_id=detail.policy.id,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename="main.pdf",
        file_ext="pdf",
        mime_type="application/pdf",
        file_size=100,
        sha256="s" * 64,
        object_key="contracts/2026/01/a",
        status=ArchiveStatus.ARCHIVED,
        registered_by=7,
        registered_at=utcnow(),
        remark=None,
    )

    loaded = await policy_service.get_policy_detail(
        policy_id=detail.policy.id,
        policy_repo=repos.policy,
        product_repo=repos.product,
        customer_repo=repos.customer,
        archive_repo=repos.archive,
    )
    assert loaded.policy.policy_number == "P-0001"
    assert loaded.product == product
    assert loaded.policyholder == holder
    assert loaded.insured == insured
    assert loaded.archives == (archive,)

    looked_up = await policy_service.lookup_policy(
        policy_number=" P-0001 ",
        policy_repo=repos.policy,
        product_repo=repos.product,
        customer_repo=repos.customer,
        archive_repo=repos.archive,
    )
    assert looked_up.policy.id == detail.policy.id

    with pytest.raises(DomainError) as not_found:
        await policy_service.lookup_policy(
            policy_number="P-NOPE",
            policy_repo=repos.policy,
            product_repo=repos.product,
            customer_repo=repos.customer,
            archive_repo=repos.archive,
        )
    assert not_found.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(DomainError) as blank:
        await policy_service.lookup_policy(
            policy_number="   ",
            policy_repo=repos.policy,
            product_repo=repos.product,
            customer_repo=repos.customer,
            archive_repo=repos.archive,
        )
    assert blank.value.code == ErrorCode.VALIDATION_ERROR

    with pytest.raises(DomainError) as missing:
        await policy_service.get_policy_detail(
            policy_id=999999,
            policy_repo=repos.policy,
            product_repo=repos.product,
            customer_repo=repos.customer,
            archive_repo=repos.archive,
        )
    assert missing.value.code == ErrorCode.NOT_FOUND


async def _update(
    session: FakeSession,
    repos: _Repos,
    policy_id: int,
    **kwargs: object,
):  # type: ignore[no-untyped-def]
    return await policy_service.update_policy(
        session,  # type: ignore[arg-type]
        policy_repo=repos.policy,
        product_repo=repos.product,
        customer_repo=repos.customer,
        archive_repo=repos.archive,
        audit_repo=repos.audit,
        actor=_actor(),
        policy_id=policy_id,
        **kwargs,  # type: ignore[arg-type]
    )


async def test_update_policy_rules() -> None:
    repos = _Repos()
    session, product1, _, _, detail = await _register_existing(repos)
    product2 = await _seed_product(repos, code="MEDICAL", name="医疗险")
    policy_id = detail.policy.id

    updated = await _update(
        session,
        repos,
        policy_id,
        expiry_date=date(2027, 6, 1),
        remark="新备注",
        remark_provided=True,
    )
    assert updated.policy.expiry_date == date(2027, 6, 1)
    assert updated.policy.remark == "新备注"
    assert repos.audit.records[-1].action is AuditAction.POLICY_UPDATE
    assert repos.audit.records[-1].detail == {"changed": ["expiry_date", "remark"]}

    changed_product = await _update(session, repos, policy_id, product_id=product2.id)
    assert changed_product.policy.product_id == product2.id
    assert changed_product.product == product2

    # 原险种保持不变时，即使已停用也允许修改其他字段
    disabled2 = await repos.product.update(replace(product2, status=ProductStatus.DISABLED))
    same_product = await _update(
        session, repos, policy_id, product_id=disabled2.id, remark=None, remark_provided=True
    )
    assert same_product.policy.remark is None

    # 切换到已停用的险种被拒
    await repos.product.update(replace(product1, status=ProductStatus.DISABLED))
    with pytest.raises(DomainError) as inactive:
        await _update(session, repos, policy_id, product_id=product1.id)
    assert inactive.value.code == ErrorCode.VALIDATION_ERROR
    assert inactive.value.errors
    assert inactive.value.errors[0]["field"] == "product_id"

    # 日期倒置被拒
    with pytest.raises(DomainError) as bad_dates:
        await _update(session, repos, policy_id, effective_date=date(2027, 7, 1))
    assert bad_dates.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_dates.value.errors
    assert bad_dates.value.errors[0]["field"] == "expiry_date"

    with pytest.raises(DomainError) as missing_product:
        await _update(session, repos, policy_id, product_id=999)
    assert missing_product.value.code == ErrorCode.NOT_FOUND

    with pytest.raises(DomainError) as missing_policy:
        await _update(session, repos, 999, remark="x", remark_provided=True)
    assert missing_policy.value.code == ErrorCode.NOT_FOUND

    # 存在已归档档案 → 保单锁定
    await repos.archive.create(
        policy_id=policy_id,
        contract_name="主合同",
        category=FileCategory.MAIN_CONTRACT,
        original_filename="main.pdf",
        file_ext="pdf",
        mime_type="application/pdf",
        file_size=100,
        sha256="s" * 64,
        object_key="contracts/2026/01/lock",
        status=ArchiveStatus.ARCHIVED,
        registered_by=7,
        registered_at=utcnow(),
        remark=None,
    )
    with pytest.raises(DomainError) as locked:
        await _update(session, repos, policy_id, remark="不允许", remark_provided=True)
    assert locked.value.code == ErrorCode.POLICY_LOCKED_BY_ARCHIVED

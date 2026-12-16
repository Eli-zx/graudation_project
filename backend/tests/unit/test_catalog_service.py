"""险种字典与客户应用服务单元测试（Fake 仓储，不触达 IO）。"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.exc import IntegrityError

from app.core.deps import Actor
from app.core.security import FernetCipher, IdNumberHasher
from app.domain.enums import AuditAction, IdType, ProductStatus
from app.domain.errors import DomainError, ErrorCode
from app.services import customer_service, product_service
from tests.fakes import (
    FakeSession,
    InMemoryAuditRepository,
    InMemoryCustomerRepository,
    InMemoryInsuranceProductRepository,
)

HASHER = IdNumberHasher("unit-test-id-hash-secret-0123456789")


def _actor() -> Actor:
    return Actor(
        id=3,
        username="admin",
        real_name="管理员",
        permissions=frozenset({"product:manage", "archive:create"}),
    )


def _cipher() -> FernetCipher:
    return FernetCipher(Fernet.generate_key().decode())


async def test_product_create_success_and_audit() -> None:
    session = FakeSession()
    repo = InMemoryInsuranceProductRepository()
    audit = InMemoryAuditRepository()

    product = await product_service.create_product(
        session,  # type: ignore[arg-type]
        product_repo=repo,
        audit_repo=audit,
        actor=_actor(),
        code=" NEW_PROD ",
        name=" 新险种 ",
    )

    assert product.code == "NEW_PROD"
    assert product.name == "新险种"
    assert product.status is ProductStatus.ACTIVE
    assert session.commits == 1
    assert audit.records[-1].action is AuditAction.PRODUCT_CREATE
    assert audit.records[-1].detail == {"code": "NEW_PROD", "name": "新险种"}


async def test_product_create_duplicates_and_validation() -> None:
    session = FakeSession()
    repo = InMemoryInsuranceProductRepository()
    audit = InMemoryAuditRepository()
    await repo.create(code="TERM_LIFE", name="定期寿险")

    with pytest.raises(DomainError) as dup_code:
        await product_service.create_product(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            code="TERM_LIFE",
            name="另一名称",
        )
    assert dup_code.value.code == ErrorCode.DUPLICATE_RESOURCE

    with pytest.raises(DomainError) as dup_name:
        await product_service.create_product(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            code="OTHER_CODE",
            name="定期寿险",
        )
    assert dup_name.value.code == ErrorCode.DUPLICATE_RESOURCE

    for code, name, field in [
        ("a", "短编码", "code"),
        ("BAD CODE", "含空格", "code"),
        ("GOOD_CODE", "   ", "name"),
    ]:
        with pytest.raises(DomainError) as exc_info:
            await product_service.create_product(
                session,  # type: ignore[arg-type]
                product_repo=repo,
                audit_repo=audit,
                actor=_actor(),
                code=code,
                name=name,
            )
        assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
        assert exc_info.value.errors
        assert exc_info.value.errors[0]["field"] == field
    assert session.commits == 0
    assert audit.records == []


async def test_product_update_and_status_rules() -> None:
    session = FakeSession()
    repo = InMemoryInsuranceProductRepository()
    audit = InMemoryAuditRepository()
    p1 = await repo.create(code="P1", name="产品一")
    await repo.create(code="P2", name="产品二")

    updated = await product_service.update_product(
        session,  # type: ignore[arg-type]
        product_repo=repo,
        audit_repo=audit,
        actor=_actor(),
        product_id=p1.id,
        code="P1_NEW",
        name="产品一新名",
    )
    assert updated.code == "P1_NEW"
    assert audit.records[-1].action is AuditAction.PRODUCT_UPDATE

    # 改成自己的编码/名称不算重复
    same = await product_service.update_product(
        session,  # type: ignore[arg-type]
        product_repo=repo,
        audit_repo=audit,
        actor=_actor(),
        product_id=p1.id,
        code="P1_NEW",
        name="产品一新名",
    )
    assert same.code == "P1_NEW"

    with pytest.raises(DomainError) as dup_code:
        await product_service.update_product(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            product_id=p1.id,
            code="P2",
            name="产品一新名",
        )
    assert dup_code.value.code == ErrorCode.DUPLICATE_RESOURCE

    with pytest.raises(DomainError) as dup_name:
        await product_service.update_product(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            product_id=p1.id,
            code="P1_NEW",
            name="产品二",
        )
    assert dup_name.value.code == ErrorCode.DUPLICATE_RESOURCE

    with pytest.raises(DomainError) as missing:
        await product_service.update_product(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            product_id=999,
            code="P9",
            name="不存在",
        )
    assert missing.value.code == ErrorCode.NOT_FOUND

    disabled = await product_service.set_product_status(
        session,  # type: ignore[arg-type]
        product_repo=repo,
        audit_repo=audit,
        actor=_actor(),
        product_id=p1.id,
        status=ProductStatus.DISABLED,
    )
    assert disabled.status is ProductStatus.DISABLED
    assert audit.records[-1].action is AuditAction.PRODUCT_STATUS
    assert audit.records[-1].detail == {"status": "disabled"}
    assert [p.id for p in await repo.list()] == [2]

    with pytest.raises(DomainError) as missing_status:
        await product_service.set_product_status(
            session,  # type: ignore[arg-type]
            product_repo=repo,
            audit_repo=audit,
            actor=_actor(),
            product_id=999,
            status=ProductStatus.DISABLED,
        )
    assert missing_status.value.code == ErrorCode.NOT_FOUND


async def test_customer_search_validation_and_matching() -> None:
    repo = InMemoryCustomerRepository()
    created = await repo.create(
        name="张三",
        id_type=IdType.ID_CARD,
        id_number_encrypted="enc",
        id_number_hash=HASHER.hash("36010219900101123X"),
        id_number_masked="360***********123X",
        phone="13800000000",
        created_by=1,
    )
    await repo.create(
        name="李四",
        id_type=IdType.PASSPORT,
        id_number_encrypted="enc2",
        id_number_hash=HASHER.hash("E12345678"),
        id_number_masked="E12***78",
        phone=None,
        created_by=1,
    )

    with pytest.raises(DomainError) as no_params:
        await customer_service.search_customers(
            customer_repo=repo, keyword=None, id_type=None, id_number=None, hasher=HASHER
        )
    assert no_params.value.code == ErrorCode.VALIDATION_ERROR
    assert no_params.value.errors
    assert no_params.value.errors[0]["field"] == "keyword"

    with pytest.raises(DomainError) as no_type:
        await customer_service.search_customers(
            customer_repo=repo,
            keyword=None,
            id_type=None,
            id_number="360102199001011234",
            hasher=HASHER,
        )
    assert no_type.value.code == ErrorCode.VALIDATION_ERROR
    assert no_type.value.errors
    assert no_type.value.errors[0]["field"] == "id_type"

    with pytest.raises(DomainError) as bad_format:
        await customer_service.search_customers(
            customer_repo=repo,
            keyword=None,
            id_type=IdType.ID_CARD,
            id_number="12345",
            hasher=HASHER,
        )
    assert bad_format.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_format.value.errors
    assert bad_format.value.errors[0]["field"] == "id_number"

    by_name = await customer_service.search_customers(
        customer_repo=repo, keyword=" 张 ", id_type=None, id_number=None, hasher=HASHER
    )
    assert [c.id for c in by_name] == [created.id]

    by_identity = await customer_service.search_customers(
        customer_repo=repo,
        keyword=None,
        id_type=IdType.ID_CARD,
        id_number=" 36010219900101123x ",
        hasher=HASHER,
    )
    assert [c.id for c in by_identity] == [created.id]

    none_found = await customer_service.search_customers(
        customer_repo=repo, keyword="不存在", id_type=None, id_number=None, hasher=HASHER
    )
    assert none_found == []


async def test_find_or_create_customer_rules() -> None:
    session = FakeSession()
    repo = InMemoryCustomerRepository()
    cipher = _cipher()

    created = await customer_service.find_or_create_customer(
        session,  # type: ignore[arg-type]
        customer_repo=repo,
        created_by=5,
        name=" 张三 ",
        id_type=IdType.ID_CARD,
        id_number="360102199001011234",
        phone="13800000000",
        cipher=cipher,
        hasher=HASHER,
    )
    assert created.name == "张三"
    assert created.id_number_encrypted != "360102199001011234"
    assert cipher.decrypt(created.id_number_encrypted) == "360102199001011234"
    assert created.id_number_hash == HASHER.hash("360102199001011234")
    assert created.id_number_masked == "360***********1234"
    assert created.created_by == 5
    assert session.savepoints == 1

    reused = await customer_service.find_or_create_customer(
        session,  # type: ignore[arg-type]
        customer_repo=repo,
        created_by=5,
        name="改名尝试",
        id_type=IdType.ID_CARD,
        id_number="360102199001011234",
        phone=None,
        cipher=cipher,
        hasher=HASHER,
    )
    assert reused == created
    assert len(repo._customers) == 1  # noqa: SLF001

    with pytest.raises(DomainError) as bad_name:
        await customer_service.find_or_create_customer(
            session,  # type: ignore[arg-type]
            customer_repo=repo,
            created_by=5,
            name="   ",
            id_type=IdType.ID_CARD,
            id_number="110101199001011234",
            phone=None,
            cipher=cipher,
            hasher=HASHER,
        )
    assert bad_name.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_name.value.errors
    assert bad_name.value.errors[0]["field"] == "name"

    with pytest.raises(DomainError) as bad_phone:
        await customer_service.find_or_create_customer(
            session,  # type: ignore[arg-type]
            customer_repo=repo,
            created_by=5,
            name="李四",
            id_type=IdType.ID_CARD,
            id_number="110101199001011234",
            phone="abc",
            cipher=cipher,
            hasher=HASHER,
        )
    assert bad_phone.value.code == ErrorCode.VALIDATION_ERROR
    assert bad_phone.value.errors
    assert bad_phone.value.errors[0]["field"] == "phone"

    # 保存点冲突且回查不到 → 原样抛出 IntegrityError（由上层处理）
    repo.raise_integrity_on_create = True
    with pytest.raises(IntegrityError):
        await customer_service.find_or_create_customer(
            session,  # type: ignore[arg-type]
            customer_repo=repo,
            created_by=5,
            name="王五",
            id_type=IdType.ID_CARD,
            id_number="110101199001011234",
            phone=None,
            cipher=cipher,
            hasher=HASHER,
        )

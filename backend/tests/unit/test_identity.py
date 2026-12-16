"""证件号规范化/校验/脱敏与密码策略的单元测试。"""

from __future__ import annotations

import pytest

from app.domain.enums import IdType
from app.domain.errors import DomainError, ErrorCode
from app.domain.identity import (
    mask_id_number,
    normalize_id_number,
    validate_id_number,
    validate_password_policy,
)


@pytest.mark.parametrize(
    ("id_type", "raw", "expected"),
    [
        (IdType.ID_CARD, " 36010219900101123x ", "36010219900101123X"),
        (IdType.ID_CARD, "3601 0219 9001 0112 34", "360102199001011234"),
        (IdType.PASSPORT, " e12345678\n", "E12345678"),
        (IdType.CREDIT_CODE, "91110000 ma01 234567", "91110000MA01234567"),
        (IdType.OTHER, " Ab-12/34 ", "Ab-12/34"),
    ],
)
def test_normalize_id_number(id_type: IdType, raw: str, expected: str) -> None:
    assert normalize_id_number(id_type, raw) == expected


@pytest.mark.parametrize(
    ("id_type", "raw", "expected"),
    [
        (IdType.ID_CARD, "360102199001011234", "360102199001011234"),
        (IdType.ID_CARD, "36010219900101123x", "36010219900101123X"),
        (IdType.PASSPORT, "ab123456", "AB123456"),
        (IdType.PASSPORT, "A1B2C", "A1B2C"),
        (IdType.CREDIT_CODE, "91110000ma01234567", "91110000MA01234567"),
        (IdType.OTHER, "cert-017/2", "cert-017/2"),
    ],
)
def test_validate_id_number_accepts_valid(id_type: IdType, raw: str, expected: str) -> None:
    assert validate_id_number(id_type, raw) == expected


@pytest.mark.parametrize(
    ("id_type", "raw"),
    [
        (IdType.ID_CARD, "36010219900101123"),  # 17 位
        (IdType.ID_CARD, "36010219900101123A"),  # 末位非 X
        (IdType.ID_CARD, "3601021990010112345"),  # 19 位
        (IdType.PASSPORT, "AB12"),  # 过短
        (IdType.PASSPORT, "AB123456789012345678901"),  # 21 位
        (IdType.PASSPORT, "AB-12345"),  # 非法字符
        (IdType.CREDIT_CODE, "91110000MA0123456"),  # 17 位
        (IdType.OTHER, "abc"),  # 过短
        (IdType.OTHER, "a" * 41),  # 过长
        (IdType.OTHER, "证书 12345"),  # 非法字符
    ],
)
def test_validate_id_number_rejects_invalid(id_type: IdType, raw: str) -> None:
    with pytest.raises(DomainError) as exc_info:
        validate_id_number(id_type, raw)

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.http_status == 400
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "id_number"


def test_validate_id_number_rejects_unknown_type() -> None:
    with pytest.raises(DomainError) as exc_info:
        validate_id_number("military_id", "12345678")

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.errors == [{"field": "id_type", "message": "证件类型不合法"}]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", ""),
        ("1234", "****"),
        ("12345678", "********"),  # 长度 8 全部掩码
        ("123456789", "123**6789"),  # 长度 9：前3 + 2* + 后4
        ("360102199001", "360*****9001"),  # 长度 12：前3 + 5* + 后4
        ("36010219900101123X", "360***********123X"),  # 长度 18：前3 + 11* + 后4
    ],
)
def test_mask_id_number(value: str, expected: str) -> None:
    assert mask_id_number(value) == expected


def test_mask_never_reveals_middle() -> None:
    masked = mask_id_number("360102199001011234")

    assert masked.startswith("360")
    assert masked.endswith("1234")
    assert "*" in masked
    assert "1990010" not in masked


@pytest.mark.parametrize(
    "password",
    [
        "Abcd1234",  # 恰好 8 位
        "Abcd1234!@#$",  # 允许任意特殊字符
        "A" * 63 + "1",  # 恰好 64 位
        "Passw0rd",
    ],
)
def test_password_policy_accepts_valid(password: str) -> None:
    validate_password_policy(password)  # 不抛异常即通过


@pytest.mark.parametrize(
    "password",
    [
        "Ab1",  # 过短
        "Abc1234",  # 7 位
        "abcdefgh",  # 纯字母
        "12345678",  # 纯数字
        "!@#$%^&*",  # 无字母数字
        "A" * 64 + "1",  # 65 位
        "中" * 25 + "a1",  # 27 字符但 UTF-8 超过 72 字节
    ],
)
def test_password_policy_rejects_invalid(password: str) -> None:
    with pytest.raises(DomainError) as exc_info:
        validate_password_policy(password)

    assert exc_info.value.code == ErrorCode.VALIDATION_ERROR
    assert exc_info.value.http_status == 400
    assert exc_info.value.errors
    assert exc_info.value.errors[0]["field"] == "password"

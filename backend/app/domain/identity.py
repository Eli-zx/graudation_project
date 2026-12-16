"""客户证件号与密码策略的领域纯函数（不依赖框架与加密库）。"""

from __future__ import annotations

import re

from app.domain.enums import IdType
from app.domain.errors import DomainError, ErrorCode

# 基础格式校验（不校验校验位），Spec 7.4
_ID_PATTERNS: dict[IdType, re.Pattern[str]] = {
    IdType.ID_CARD: re.compile(r"^[0-9]{17}[0-9X]$"),
    IdType.PASSPORT: re.compile(r"^[A-Z0-9]{5,20}$"),
    IdType.CREDIT_CODE: re.compile(r"^[0-9A-Z]{18}$"),
    IdType.OTHER: re.compile(r"^[A-Za-z0-9\-/]{4,40}$"),
}

_UPPERCASE_TYPES = frozenset({IdType.ID_CARD, IdType.PASSPORT, IdType.CREDIT_CODE})

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 64
PASSWORD_MAX_BYTES = 72  # bcrypt 只处理前 72 字节

_ASCII_LETTER = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"[0-9]")


def normalize_id_number(id_type: IdType | str, raw: str) -> str:
    """去除所有空白字符；身份证/护照/统一社会信用代码转大写。"""
    cleaned = "".join(raw.split())
    normalized_type = IdType(id_type)
    if normalized_type in _UPPERCASE_TYPES:
        return cleaned.upper()
    return cleaned


def validate_id_number(id_type: IdType | str, raw: str) -> str:
    """规范化并校验证件号格式，返回规范化值；不合法抛 DomainError(VALIDATION_ERROR)。"""
    try:
        normalized_type = IdType(id_type)
    except ValueError as exc:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "证件类型不合法",
            errors=[{"field": "id_type", "message": "证件类型不合法"}],
        ) from exc

    normalized = normalize_id_number(normalized_type, raw)
    if not _ID_PATTERNS[normalized_type].match(normalized):
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "证件号码格式不正确",
            errors=[{"field": "id_number", "message": "证件号码格式不正确"}],
        )
    return normalized


def mask_id_number(value: str) -> str:
    """脱敏展示：长度 ≤ 8 全部掩码；否则保留前 3 位与后 4 位。"""
    length = len(value)
    if length <= 8:
        return "*" * length
    return f"{value[:3]}{'*' * (length - 7)}{value[-4:]}"


def validate_password_policy(password: str) -> None:
    """密码策略：8~64 个字符、UTF-8 字节数 ≤ 72、至少含 1 个字母和 1 个数字。"""
    errors: list[dict[str, str]] = []
    if len(password) < PASSWORD_MIN_LENGTH:
        errors.append(
            {"field": "password", "message": f"密码长度不能少于 {PASSWORD_MIN_LENGTH} 位"}
        )
    if len(password) > PASSWORD_MAX_LENGTH:
        errors.append(
            {"field": "password", "message": f"密码长度不能超过 {PASSWORD_MAX_LENGTH} 位"}
        )
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        errors.append({"field": "password", "message": "密码过长，请减少非 ASCII 字符"})
    if not _ASCII_LETTER.search(password) or not _DIGIT.search(password):
        errors.append({"field": "password", "message": "密码必须同时包含字母和数字"})

    if errors:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            errors[0]["message"],
            errors=errors,
        )

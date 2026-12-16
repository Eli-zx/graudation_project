"""用户管理接口的请求/响应 Pydantic 模型。"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


def _strip_to_none(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _check_phone(value: str | None) -> str | None:
    if value is not None and not _PHONE_PATTERN.match(value):
        raise ValueError("联系电话格式不正确")
    return value


class RoleBriefOut(BaseModel):
    id: int
    code: str
    name: str


class UserOut(BaseModel):
    id: int
    username: str
    real_name: str
    phone: str | None
    status: str
    must_change_password: bool
    roles: list[RoleBriefOut]
    created_at: str
    updated_at: str


class UserListOut(BaseModel):
    items: list[UserOut]
    total: int
    page: int
    page_size: int


class CreateUserRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(max_length=128)
    real_name: str = Field(min_length=1, max_length=50)
    phone: str | None = None
    role_ids: list[int] = Field(min_length=1)

    @field_validator("username", "real_name", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone", mode="before")
    @classmethod
    def _normalize_phone(cls, value: object) -> object:
        return _strip_to_none(value)

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        return _check_phone(value)


class UpdateUserRequest(BaseModel):
    real_name: str | None = Field(default=None, min_length=1, max_length=50)
    phone: str | None = None
    status: str | None = None
    role_ids: list[int] | None = None

    @field_validator("real_name", mode="before")
    @classmethod
    def _strip_real_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone", mode="before")
    @classmethod
    def _normalize_phone(cls, value: object) -> object:
        return _strip_to_none(value)

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        return _check_phone(value)

    @field_validator("status")
    @classmethod
    def _validate_status(cls, value: str | None) -> str | None:
        if value is not None and value not in {"active", "disabled"}:
            raise ValueError("状态只能为 active 或 disabled")
        return value


class ApproveUserRequest(BaseModel):
    role_ids: list[int] = Field(min_length=1)


class ResetPasswordRequest(BaseModel):
    new_password: str = Field(max_length=128)

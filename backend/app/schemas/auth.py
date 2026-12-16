"""认证接口的请求/响应 Pydantic 模型。"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator

_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    password: str = Field(max_length=128)
    real_name: str = Field(min_length=1, max_length=50)
    phone: str | None = None

    @field_validator("username", "real_name", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("phone", mode="before")
    @classmethod
    def _normalize_phone(cls, value: object) -> object:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("phone")
    @classmethod
    def _validate_phone(cls, value: str | None) -> str | None:
        if value is not None and not _PHONE_PATTERN.match(value):
            raise ValueError("联系电话格式不正确")
        return value


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def _strip_username(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(max_length=128)


class RoleOut(BaseModel):
    id: int
    code: str
    name: str


class MenuOut(BaseModel):
    key: str
    title: str
    path: str
    permission: str


class UserOut(BaseModel):
    id: int
    username: str
    real_name: str
    phone: str | None
    must_change_password: bool
    roles: list[RoleOut]
    permissions: list[str]
    menus: list[MenuOut]


class LoginDataOut(BaseModel):
    access_token: str
    token_type: str
    must_change_password: bool
    user: UserOut


class RegisterDataOut(BaseModel):
    id: int
    username: str
    real_name: str
    phone: str | None
    status: str

"""保单登记/查询/修改接口的请求/响应 Pydantic 模型。"""

from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.enums import IdType

_PHONE_PATTERN = re.compile(r"^[0-9+\-]{6,20}$")


def _strip_to_none(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


class ExistingCustomerRef(BaseModel):
    """引用已有客户。"""

    model_config = ConfigDict(extra="forbid")

    customer_id: int = Field(ge=1)


class NewCustomerRef(BaseModel):
    """内联新建/按证件号摘要复用客户。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    id_type: IdType
    id_number: str = Field(min_length=1, max_length=64)
    phone: str | None = None

    @field_validator("name", "id_number", mode="before")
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
        if value is not None and not _PHONE_PATTERN.match(value):
            raise ValueError("联系电话格式不正确")
        return value


CustomerRef = ExistingCustomerRef | NewCustomerRef


class RegisterPolicyRequest(BaseModel):
    policy_number: str = Field(min_length=4, max_length=50, pattern=r"^[A-Za-z0-9_\-]+$")
    product_id: int
    effective_date: date
    expiry_date: date
    remark: str | None = Field(default=None, max_length=500)
    policyholder: CustomerRef
    insured: CustomerRef

    @field_validator("policy_number", mode="before")
    @classmethod
    def _strip_policy_number(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UpdatePolicyRequest(BaseModel):
    product_id: int | None = None
    effective_date: date | None = None
    expiry_date: date | None = None
    remark: str | None = Field(default=None, max_length=500)


class PolicyProductBrief(BaseModel):
    id: int
    code: str
    name: str
    status: str


class CustomerBrief(BaseModel):
    id: int
    name: str
    id_type: str
    id_number_masked: str
    phone: str | None


class ArchiveBrief(BaseModel):
    id: int
    contract_name: str
    category: str
    status: str
    registered_at: str
    archived_at: str | None


class PolicyOut(BaseModel):
    id: int
    policy_number: str
    product: PolicyProductBrief
    effective_date: str
    expiry_date: str
    remark: str | None
    policyholder: CustomerBrief
    insured: CustomerBrief
    archives: list[ArchiveBrief]
    created_by: int
    created_at: str
    updated_at: str


class PolicyListItemOut(BaseModel):
    id: int
    policy_number: str
    product_id: int
    product_name: str
    policyholder_name: str
    insured_name: str
    effective_date: str
    expiry_date: str
    archive_count: int
    archived_count: int
    created_by: int
    created_by_name: str | None
    created_at: str
    updated_at: str
    remark: str | None

"""险种字典接口的请求/响应 Pydantic 模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import ProductStatus


class ProductOut(BaseModel):
    id: int
    code: str
    name: str
    status: str
    created_at: str
    updated_at: str


class CreateProductRequest(BaseModel):
    code: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=100)

    @field_validator("code", "name", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class UpdateProductRequest(BaseModel):
    code: str = Field(min_length=2, max_length=50, pattern=r"^[A-Za-z0-9_]+$")
    name: str = Field(min_length=1, max_length=100)

    @field_validator("code", "name", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class SetProductStatusRequest(BaseModel):
    status: ProductStatus

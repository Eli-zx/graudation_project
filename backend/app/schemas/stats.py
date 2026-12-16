"""统计看板接口响应模型。"""

from __future__ import annotations

from pydantic import BaseModel


class StatusSliceOut(BaseModel):
    status: str
    label: str
    count: int


class ProductSliceOut(BaseModel):
    product_id: int
    product_name: str
    count: int


class MonthlyPointOut(BaseModel):
    month: str
    registered: int
    archived: int


class RegistrarSliceOut(BaseModel):
    user_id: int
    real_name: str
    count: int


class DashboardOut(BaseModel):
    by_status: list[StatusSliceOut]
    by_product: list[ProductSliceOut]
    monthly: list[MonthlyPointOut]
    by_registrar: list[RegistrarSliceOut]

"""客户搜索接口响应模型（只输出脱敏证件号）。"""

from __future__ import annotations

from pydantic import BaseModel


class CustomerOut(BaseModel):
    id: int
    name: str
    id_type: str
    id_number_masked: str
    phone: str | None

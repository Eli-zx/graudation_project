"""审计日志查询接口响应模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class AuditLogOut(BaseModel):
    id: int
    user_id: int | None
    username: str | None
    action: str
    resource_type: str
    resource_id: str | None
    result: str
    detail: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None
    created_at: str


class AuditLogListOut(BaseModel):
    items: list[AuditLogOut]
    total: int
    page: int
    page_size: int

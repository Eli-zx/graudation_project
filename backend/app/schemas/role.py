"""角色与权限点接口的请求/响应 Pydantic 模型。"""

from __future__ import annotations

from pydantic import BaseModel


class PermissionOut(BaseModel):
    id: int
    code: str
    name: str
    module: str
    type: str
    sort_order: int


class RoleOut(BaseModel):
    id: int
    code: str
    name: str
    description: str | None
    is_builtin: bool
    permission_ids: list[int]
    permission_codes: list[str]


class UpdateRolePermissionsRequest(BaseModel):
    permission_ids: list[int]

"""统一成功响应体：{"code": "OK", "message": "ok", "data": ...}。"""

from __future__ import annotations

from typing import Any


def ok(data: Any = None) -> dict[str, Any]:
    return {"code": "OK", "message": "ok", "data": data}

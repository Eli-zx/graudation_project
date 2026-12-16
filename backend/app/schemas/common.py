"""统一成功响应体与时间序列化工具。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def ok(data: Any = None) -> dict[str, Any]:
    return {"code": "OK", "message": "ok", "data": data}


def iso_utc(value: datetime) -> str:
    """UTC naive datetime -> ISO 8601（带 Z）。"""
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return aware.isoformat().replace("+00:00", "Z")

"""结构化日志（loguru）：控制台 + 轮转文件双输出、request_id 注入、敏感键脱敏。"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any

from loguru import logger

from app.core.config import Settings

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

DEFAULT_REQUEST_ID = "-"

_LOG_FORMAT = (
    "{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<7} | {extra[request_id]} "
    "| {name}:{function}:{line} | {message}"
)

# 只作为「键名」判定：命中即把 extra 中的值替换为 ***
_SENSITIVE_KEY_PARTS = ("password", "secret", "token", "authorization")
_EXACT_SENSITIVE_KEYS = frozenset({"id_number", "id_number_encrypted"})


def get_request_id() -> str | None:
    return request_id_ctx.get()


def set_request_id(request_id: str) -> Token[str | None]:
    return request_id_ctx.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    request_id_ctx.reset(token)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    if lowered in _EXACT_SENSITIVE_KEYS:
        return True
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return redact_mapping(value)
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item) for item in value)
    return value


def redact_mapping(data: Mapping[str, Any]) -> dict[str, Any]:
    """递归脱敏敏感键（密码/Token/密钥/证件号等），返回新字典。"""
    return {
        str(key): ("***" if _is_sensitive_key(str(key)) else _redact_value(value))
        for key, value in data.items()
    }


def _patcher(record: Any) -> None:
    extra: dict[str, Any] = record["extra"]
    if not extra.get("request_id"):
        extra["request_id"] = get_request_id() or DEFAULT_REQUEST_ID
    for key in list(extra.keys()):
        if key != "request_id" and _is_sensitive_key(str(key)):
            extra[key] = "***"


def setup_logging(settings: Settings) -> None:
    """初始化 loguru：移除默认 sink，添加控制台与轮转文件双输出。"""
    logger.remove()
    logger.configure(patcher=_patcher)

    log_path = Path(settings.log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    level = settings.log_level.upper()

    logger.add(
        sys.stderr,
        level=level,
        format=_LOG_FORMAT,
        backtrace=False,
        diagnose=False,
    )
    logger.add(
        str(log_path),
        level=level,
        format=_LOG_FORMAT,
        encoding="utf-8",
        rotation="10 MB",
        retention="14 days",
        backtrace=False,
        diagnose=False,
    )

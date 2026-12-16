"""请求中间件（纯 ASGI 实现，避免 BaseHTTPMiddleware 对流式响应的缓冲问题）。

- RequestIdMiddleware：读取/生成 X-Request-Id，写入 scope.state 与日志上下文，回写响应头；
- AccessLogMiddleware：请求完成后记录 method/path/status/duration_ms/user_id/request_id，
  不记录请求体与查询串（避免 id_number 等敏感参数进入日志）。
"""

from __future__ import annotations

import re
import time
from uuid import uuid4

from loguru import logger
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import get_request_id, reset_request_id, set_request_id

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9\-]{1,64}$")


class RequestIdMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = Headers(scope=scope).get("x-request-id", "")
        request_id = incoming if _REQUEST_ID_PATTERN.match(incoming) else uuid4().hex

        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        token = set_request_id(request_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-Id"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            reset_request_id(token)


class AccessLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()
        status_code = 0

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            if status_code == 0:
                status_code = 500
            state = scope.get("state") or {}
            request_id = state.get("request_id") or get_request_id() or "-"
            user_id = state.get("user_id", "-")
            message_text = (
                f"access method={scope.get('method', '-')} path={scope.get('path', '-')} "
                f"status={status_code} duration_ms={duration_ms:.1f} user_id={user_id}"
            )
            log = logger.bind(request_id=request_id)
            if status_code >= 500:
                log.error(message_text)
            elif status_code >= 400:
                log.warning(message_text)
            else:
                log.info(message_text)

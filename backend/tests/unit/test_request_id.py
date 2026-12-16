"""RequestIdMiddleware 与 AccessLogMiddleware 测试。"""

from __future__ import annotations

import re
from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI, Request
from loguru import logger

from app.core.logging import get_request_id
from app.core.middleware import AccessLogMiddleware, RequestIdMiddleware


@pytest.fixture(autouse=True)
def _isolate_logger() -> Iterator[None]:
    logger.remove()
    yield
    logger.remove()


def _make_app(captured: list[str]) -> FastAPI:
    app = FastAPI()
    # 后添加的在外层：RequestId 包住 AccessLog
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        return {"pong": "ok"}

    @app.get("/whoami")
    async def whoami(request: Request) -> dict[str, str]:
        request.state.user_id = 42
        return {"ok": "1"}

    @app.get("/explode")
    async def explode() -> dict[str, str]:
        raise RuntimeError("boom")

    logger.add(
        lambda message: captured.append(str(message)),
        format="{extra[request_id]} | {message}",
        level="DEBUG",
    )
    return app


async def _get(app: FastAPI, url: str, headers: dict[str, str] | None = None) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(url, headers=headers)


async def test_generates_request_id_when_missing() -> None:
    captured: list[str] = []
    app = _make_app(captured)

    response = await _get(app, "/ping")

    request_id = response.headers["x-request-id"]
    assert response.status_code == 200
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert any(line.startswith(f"{request_id} | ") for line in captured)
    assert get_request_id() is None  # 请求结束后上下文已清理


async def test_echoes_valid_incoming_request_id() -> None:
    captured: list[str] = []
    app = _make_app(captured)

    response = await _get(app, "/ping", headers={"X-Request-Id": "abc-123"})

    assert response.headers["x-request-id"] == "abc-123"


@pytest.mark.parametrize(
    "bad_value",
    [
        "bad id!<script>",
        "x" * 65,
        "",
        "space not allowed",
        "semi;colon",
    ],
)
async def test_replaces_invalid_incoming_request_id(bad_value: str) -> None:
    captured: list[str] = []
    app = _make_app(captured)

    response = await _get(app, "/ping", headers={"X-Request-Id": bad_value})

    request_id = response.headers["x-request-id"]
    assert request_id != bad_value
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)


async def test_access_log_contains_basic_fields_and_user_id() -> None:
    captured: list[str] = []
    app = _make_app(captured)

    await _get(app, "/whoami", headers={"X-Request-Id": "trace-log"})

    access_lines = [line for line in captured if "access method=GET" in line]
    assert len(access_lines) == 1
    line = access_lines[0]
    assert line.startswith("trace-log | ")
    assert "path=/whoami" in line
    assert "status=200" in line
    assert "duration_ms=" in line
    assert "user_id=42" in line


async def test_access_log_drops_query_string_and_sensitive_params() -> None:
    captured: list[str] = []
    app = _make_app(captured)

    response = await _get(
        app,
        "/ping?id_number=360102199001011234&token=secret-token&password=pw123456",
        headers={"X-Request-Id": "trace-secret"},
    )

    assert response.status_code == 200
    joined = "\n".join(captured)
    assert "path=/ping" in joined
    assert "id_number" not in joined
    assert "360102199001011234" not in joined
    assert "secret-token" not in joined
    assert "password" not in joined


async def test_access_log_records_500_on_unhandled_exception() -> None:
    captured: list[str] = []
    app = _make_app(captured)

    await _get(app, "/explode", headers={"X-Request-Id": "trace-err"})

    access_lines = [line for line in captured if "access method=GET" in line]
    assert len(access_lines) == 1
    assert "path=/explode" in access_lines[0]
    assert "status=500" in access_lines[0]

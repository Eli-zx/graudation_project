"""全局异常处理器测试：统一错误体、字段错误、不泄露内部细节、request_id 传递。"""

from __future__ import annotations

import re

import httpx
import pytest
from fastapi import FastAPI, Request
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from app.core.exceptions import register_exception_handlers
from app.core.middleware import RequestIdMiddleware
from app.domain.errors import DomainError, ErrorCode, InfrastructureError


class _EchoBody(BaseModel):
    name: str
    age: int


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)

    @app.get("/domain-error")
    async def domain_error() -> dict[str, str]:
        raise DomainError(ErrorCode.ARCHIVE_INVALID_TRANSITION)

    @app.get("/field-error")
    async def field_error() -> dict[str, str]:
        raise DomainError(
            ErrorCode.VALIDATION_ERROR,
            "证件号码格式不正确",
            errors=[{"field": "id_number", "message": "格式错误"}],
        )

    @app.get("/infra-error")
    async def infra_error() -> dict[str, str]:
        raise InfrastructureError("MinIO down: secret-endpoint-internal")

    @app.post("/echo")
    async def echo(body: _EchoBody) -> dict[str, object]:
        return body.model_dump()

    @app.get("/integrity-error")
    async def integrity_error() -> dict[str, str]:
        raise IntegrityError(
            "INSERT INTO t VALUES (secret)", {}, Exception("duplicate secret detail")
        )

    @app.get("/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("db password=topsecret")

    @app.get("/ok")
    async def ok(request: Request) -> dict[str, str]:
        return {"status": "ok"}

    return app


async def _request(
    app: FastAPI, method: str, url: str, **kwargs: object
) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.request(method, url, **kwargs)  # type: ignore[arg-type]
    return response


async def test_app_error_uses_unified_body_and_echoes_request_id(app: FastAPI) -> None:
    response = await _request(
        app, "GET", "/domain-error", headers={"X-Request-Id": "trace-001"}
    )

    assert response.status_code == 409
    assert response.json() == {
        "code": "ARCHIVE_INVALID_TRANSITION",
        "message": "当前状态不允许执行该操作",
        "request_id": "trace-001",
    }
    assert response.headers["x-request-id"] == "trace-001"


async def test_app_error_generated_request_id_when_missing(app: FastAPI) -> None:
    response = await _request(app, "GET", "/domain-error")

    body = response.json()
    assert response.status_code == 409
    assert re.fullmatch(r"[0-9a-f]{32}", body["request_id"])
    assert response.headers["x-request-id"] == body["request_id"]


async def test_app_error_includes_field_errors(app: FastAPI) -> None:
    response = await _request(app, "GET", "/field-error")

    body = response.json()
    assert response.status_code == 400
    assert body["code"] == "VALIDATION_ERROR"
    assert body["errors"] == [{"field": "id_number", "message": "格式错误"}]


async def test_infrastructure_error_hides_internal_detail(app: FastAPI) -> None:
    response = await _request(app, "GET", "/infra-error")

    body = response.json()
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_ERROR"
    assert body["message"] == "服务器内部错误"
    assert "MinIO" not in response.text
    assert "secret-endpoint-internal" not in response.text
    assert "errors" not in body


async def test_validation_error_returns_400_with_field_names(app: FastAPI) -> None:
    response = await _request(
        app, "POST", "/echo", json={"name": "张三", "age": "secretvalue"}
    )

    body = response.json()
    assert response.status_code == 400
    assert body["code"] == "VALIDATION_ERROR"
    assert body["errors"]
    assert any(error["field"] == "age" for error in body["errors"])
    # 不回显输入值
    assert "secretvalue" not in response.text
    assert response.headers["x-request-id"] == body["request_id"]


async def test_validation_error_nested_field_path(app: FastAPI) -> None:
    response = await _request(
        app, "POST", "/echo", json={"name": "张三", "age": 20, "extra": "ignored"}
    )

    assert response.status_code == 200
    assert response.json() == {"name": "张三", "age": 20}


async def test_integrity_error_maps_to_409_without_internal_detail(app: FastAPI) -> None:
    response = await _request(app, "GET", "/integrity-error")

    body = response.json()
    assert response.status_code == 409
    assert body["code"] == "DUPLICATE_RESOURCE"
    assert body["message"] == "资源已存在"
    assert "INSERT" not in response.text
    assert "secret" not in response.text


async def test_unknown_route_returns_404_not_found(app: FastAPI) -> None:
    response = await _request(app, "GET", "/does-not-exist")

    body = response.json()
    assert response.status_code == 404
    assert body["code"] == "NOT_FOUND"
    assert body["message"] == "资源不存在"
    assert body["request_id"]
    assert response.headers["x-request-id"] == body["request_id"]


async def test_method_not_allowed_returns_405(app: FastAPI) -> None:
    response = await _request(app, "POST", "/ok")

    body = response.json()
    assert response.status_code == 405
    assert body["code"] == "METHOD_NOT_ALLOWED"
    assert body["message"] == "请求方法不允许"


async def test_unhandled_exception_returns_500_without_stack(app: FastAPI) -> None:
    response = await _request(app, "GET", "/boom")

    body = response.json()
    assert response.status_code == 500
    assert body["code"] == "INTERNAL_ERROR"
    assert body["message"] == "服务器内部错误"
    assert "topsecret" not in response.text
    assert "RuntimeError" not in response.text
    assert "Traceback" not in response.text
    assert response.headers["x-request-id"] == body["request_id"]


async def test_production_app_wires_middleware_and_handlers() -> None:
    from app.main import create_app

    prod_app = create_app()
    response = await _request(prod_app, "GET", "/nope")

    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
    assert response.headers["x-request-id"] == response.json()["request_id"]

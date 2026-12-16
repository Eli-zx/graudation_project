"""全局异常处理器：统一错误响应体 {code, message, request_id[, errors]}。

- AppError（含 DomainError/AuthError/InfrastructureError）→ 对应 http_status；
- RequestValidationError → 400 VALIDATION_ERROR + 字段错误（不回显输入值）；
- 未处理的 SQLAlchemy IntegrityError → 409 DUPLICATE_RESOURCE（细节只进日志）；
- StarletteHTTPException → 404 NOT_FOUND / 405 METHOD_NOT_ALLOWED 等；
- 其它未预期异常 → 500 INTERNAL_ERROR（响应不含堆栈）。
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_request_id
from app.domain.errors import ERROR_CATALOG, AppError, ErrorCode, InfrastructureError

_HTTP_STATUS_TO_CODE: dict[int, str] = {
    400: ErrorCode.VALIDATION_ERROR,
    401: ErrorCode.AUTH_REQUIRED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
}


def _request_id(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    if rid:
        return str(rid)
    return get_request_id() or "-"


def _json_error(
    request: Request,
    *,
    code: str | ErrorCode,
    message: str,
    status_code: int,
    errors: list[dict[str, str]] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = _request_id(request)
    content: dict[str, Any] = {
        "code": str(code),
        "message": message,
        "request_id": request_id,
    }
    if errors:
        content["errors"] = errors
    response_headers = {"X-Request-Id": request_id}
    if headers:
        response_headers.update(headers)
    return JSONResponse(status_code=status_code, content=content, headers=response_headers)


async def _app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    if isinstance(exc, InfrastructureError):
        # 基础设施错误：内部细节只进日志，响应统一为通用 500，不泄露内部信息
        logger.bind(request_id=_request_id(request)).opt(exception=exc).error(
            "基础设施错误 detail={}", exc.message
        )
        status_code, message = ERROR_CATALOG[ErrorCode.INTERNAL_ERROR]
        return _json_error(
            request,
            code=ErrorCode.INTERNAL_ERROR,
            message=message,
            status_code=status_code,
        )
    if exc.http_status >= 500:
        logger.bind(request_id=_request_id(request)).opt(exception=exc).error(
            "应用内部错误 code={}", exc.code
        )
    return _json_error(
        request,
        code=exc.code,
        message=exc.message,
        status_code=exc.http_status,
        errors=exc.errors,
    )


async def _validation_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors: list[dict[str, str]] = []
    for error in exc.errors():
        loc = error.get("loc", ())
        parts = [str(part) for part in loc if part not in ("body", "query", "path", "header")]
        field = ".".join(parts) or "request"
        errors.append({"field": field, "message": str(error.get("msg", "参数不合法"))})
    default_message = ERROR_CATALOG[ErrorCode.VALIDATION_ERROR][1]
    return _json_error(
        request,
        code=ErrorCode.VALIDATION_ERROR,
        message=default_message,
        status_code=400,
        errors=errors,
    )


async def _integrity_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, IntegrityError)
    logger.bind(request_id=_request_id(request)).opt(exception=exc).error(
        "未处理的数据库完整性冲突"
    )
    status_code, message = ERROR_CATALOG[ErrorCode.DUPLICATE_RESOURCE]
    return _json_error(
        request,
        code=ErrorCode.DUPLICATE_RESOURCE,
        message=message,
        status_code=status_code,
    )


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _HTTP_STATUS_TO_CODE.get(exc.status_code)
    if code is None:
        code = ErrorCode.INTERNAL_ERROR if exc.status_code >= 500 else ErrorCode.VALIDATION_ERROR
    _, message = ERROR_CATALOG[code]
    return _json_error(
        request,
        code=code,
        message=message,
        status_code=exc.status_code,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.bind(request_id=_request_id(request)).opt(exception=exc).error("未处理的服务器异常")
    status_code, message = ERROR_CATALOG[ErrorCode.INTERNAL_ERROR]
    return _json_error(
        request,
        code=ErrorCode.INTERNAL_ERROR,
        message=message,
        status_code=status_code,
    )


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(IntegrityError, _integrity_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_exception_handler)
    app.add_exception_handler(Exception, _unhandled_exception_handler)

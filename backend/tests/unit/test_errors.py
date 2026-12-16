"""错误目录与异常层次测试。"""

from __future__ import annotations

from app.domain.errors import (
    AppError,
    AuthError,
    DomainError,
    ErrorCode,
    InfrastructureError,
)


def test_catalog_defaults_applied() -> None:
    err = DomainError(ErrorCode.ARCHIVE_INVALID_TRANSITION)

    assert err.code == "ARCHIVE_INVALID_TRANSITION"
    assert err.http_status == 409
    assert err.message == "当前状态不允许执行该操作"
    assert err.errors is None


def test_custom_message_and_errors_preserved() -> None:
    err = DomainError(
        ErrorCode.VALIDATION_ERROR,
        "证件号码格式不正确",
        errors=[{"field": "id_number", "message": "格式错误"}],
    )

    assert err.code == "VALIDATION_ERROR"
    assert err.http_status == 400
    assert err.message == "证件号码格式不正确"
    assert err.errors == [{"field": "id_number", "message": "格式错误"}]


def test_auth_error_uses_catalog_status() -> None:
    err = AuthError(ErrorCode.AUTH_REQUIRED)
    assert isinstance(err, AppError)
    assert err.http_status == 401


def test_infrastructure_error_defaults_to_500() -> None:
    err = InfrastructureError()

    assert err.code == "INTERNAL_ERROR"
    assert err.http_status == 500
    assert "堆栈" not in err.message


def test_unknown_code_falls_back_to_500() -> None:
    err = AppError("SOMETHING_UNKNOWN")
    assert err.http_status == 500

"""领域错误模型：错误码目录与显式异常层次（不依赖任何框架）。"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    AUTH_INVALID_CREDENTIALS = "AUTH_INVALID_CREDENTIALS"
    AUTH_TOKEN_INVALID = "AUTH_TOKEN_INVALID"
    AUTH_TOKEN_EXPIRED = "AUTH_TOKEN_EXPIRED"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    FORBIDDEN = "FORBIDDEN"
    USER_PENDING = "USER_PENDING"
    USER_DISABLED = "USER_DISABLED"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    USERNAME_EXISTS = "USERNAME_EXISTS"
    POLICY_NUMBER_EXISTS = "POLICY_NUMBER_EXISTS"
    ARCHIVE_INVALID_TRANSITION = "ARCHIVE_INVALID_TRANSITION"
    POLICY_LOCKED_BY_ARCHIVED = "POLICY_LOCKED_BY_ARCHIVED"
    ADMIN_ROLE_IMMUTABLE = "ADMIN_ROLE_IMMUTABLE"
    LAST_ADMIN_PROTECTED = "LAST_ADMIN_PROTECTED"
    CANNOT_DISABLE_SELF = "CANNOT_DISABLE_SELF"
    USER_NOT_PENDING = "USER_NOT_PENDING"
    ARCHIVE_NOT_EDITABLE = "ARCHIVE_NOT_EDITABLE"
    ARCHIVE_NOT_DELETABLE = "ARCHIVE_NOT_DELETABLE"
    DUPLICATE_RESOURCE = "DUPLICATE_RESOURCE"
    REASON_REQUIRED = "REASON_REQUIRED"
    FILE_TYPE_NOT_ALLOWED = "FILE_TYPE_NOT_ALLOWED"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    FILE_EMPTY = "FILE_EMPTY"
    FILE_CONTENT_MISMATCH = "FILE_CONTENT_MISMATCH"
    OFD_PREVIEW_FAILED = "OFD_PREVIEW_FAILED"
    EXPORT_TOO_LARGE = "EXPORT_TOO_LARGE"
    PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"
    INTERNAL_ERROR = "INTERNAL_ERROR"


# 错误码 -> (HTTP 状态码, 默认中文提示)，与 Spec 5.2 一一对应
ERROR_CATALOG: dict[str, tuple[int, str]] = {
    ErrorCode.VALIDATION_ERROR: (400, "参数校验失败"),
    ErrorCode.AUTH_INVALID_CREDENTIALS: (401, "用户名或密码错误"),
    ErrorCode.AUTH_TOKEN_INVALID: (401, "登录凭证无效"),
    ErrorCode.AUTH_TOKEN_EXPIRED: (401, "登录已过期，请重新登录"),
    ErrorCode.AUTH_REQUIRED: (401, "请先登录"),
    ErrorCode.FORBIDDEN: (403, "没有权限执行该操作"),
    ErrorCode.USER_PENDING: (403, "账号待管理员审核"),
    ErrorCode.USER_DISABLED: (403, "账号已停用"),
    ErrorCode.NOT_FOUND: (404, "资源不存在"),
    ErrorCode.METHOD_NOT_ALLOWED: (405, "请求方法不允许"),
    ErrorCode.USERNAME_EXISTS: (409, "用户名已存在"),
    ErrorCode.POLICY_NUMBER_EXISTS: (409, "保单编号已存在"),
    ErrorCode.ARCHIVE_INVALID_TRANSITION: (409, "当前状态不允许执行该操作"),
    ErrorCode.POLICY_LOCKED_BY_ARCHIVED: (409, "保单下存在已归档档案，禁止修改"),
    ErrorCode.ADMIN_ROLE_IMMUTABLE: (409, "管理员角色权限固定，不可修改"),
    ErrorCode.LAST_ADMIN_PROTECTED: (409, "不能停用或移除最后一个启用的管理员"),
    ErrorCode.CANNOT_DISABLE_SELF: (409, "不能停用自己的账号"),
    ErrorCode.USER_NOT_PENDING: (409, "用户不是待审核状态"),
    ErrorCode.ARCHIVE_NOT_EDITABLE: (409, "当前状态不允许编辑档案"),
    ErrorCode.ARCHIVE_NOT_DELETABLE: (409, "当前状态不允许删除档案"),
    ErrorCode.DUPLICATE_RESOURCE: (409, "资源已存在"),
    ErrorCode.REASON_REQUIRED: (422, "该操作必须填写原因"),
    ErrorCode.FILE_TYPE_NOT_ALLOWED: (422, "文件类型不在允许范围内"),
    ErrorCode.FILE_TOO_LARGE: (413, "文件超过大小上限"),
    ErrorCode.FILE_EMPTY: (422, "文件内容为空"),
    ErrorCode.FILE_CONTENT_MISMATCH: (422, "文件内容与扩展名不符"),
    ErrorCode.OFD_PREVIEW_FAILED: (422, "OFD 预览转换失败，请下载原文件查看"),
    ErrorCode.EXPORT_TOO_LARGE: (422, "导出明细超过上限，请缩小筛选范围"),
    ErrorCode.PASSWORD_CHANGE_REQUIRED: (423, "请先修改密码"),
    ErrorCode.INTERNAL_ERROR: (500, "服务器内部错误"),
}

FieldError = dict[str, str]


class AppError(Exception):
    """应用显式错误基类；所有可预期错误都应继承它并携带稳定错误码。"""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        http_status: int | None = None,
        errors: list[FieldError] | None = None,
    ) -> None:
        status, default_message = ERROR_CATALOG.get(code, (500, "服务器内部错误"))
        self.code: str = str(code)
        self.message: str = message or default_message
        self.http_status: int = http_status if http_status is not None else status
        self.errors: list[FieldError] | None = errors
        super().__init__(self.message)


class DomainError(AppError):
    """业务规则/状态/校验错误（映射 4xx）。"""


class AuthError(AppError):
    """认证与会话相关错误（映射 401/403）。"""


class InfrastructureError(AppError):
    """基础设施错误（DB/MinIO/转换/导出等），内部细节只进日志。"""

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str = ErrorCode.INTERNAL_ERROR,
        http_status: int = 500,
    ) -> None:
        super().__init__(
            code,
            message or ERROR_CATALOG[ErrorCode.INTERNAL_ERROR][1],
            http_status=http_status,
        )

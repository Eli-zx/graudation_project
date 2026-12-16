"""领域枚举：与数据库 VARCHAR 列取值、接口枚举保持一致（统一语言）。"""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    DISABLED = "disabled"


class RoleCode(StrEnum):
    BUSINESS = "business"
    CLAIMS = "claims"
    SERVICE = "service"
    ADMIN = "admin"


class PermissionCode(StrEnum):
    ARCHIVE_VIEW = "archive:view"
    ARCHIVE_CREATE = "archive:create"
    ARCHIVE_UPDATE = "archive:update"
    ARCHIVE_STATUS = "archive:status"
    ARCHIVE_DELETE = "archive:delete"
    FILE_PREVIEW = "file:preview"
    FILE_DOWNLOAD = "file:download"
    STATS_VIEW = "stats:view"
    STATS_EXPORT = "stats:export"
    USER_MANAGE = "user:manage"
    ROLE_MANAGE = "role:manage"
    PRODUCT_MANAGE = "product:manage"
    AUDIT_VIEW = "audit:view"


class ProductStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class IdType(StrEnum):
    ID_CARD = "id_card"
    PASSPORT = "passport"
    CREDIT_CODE = "credit_code"
    OTHER = "other"


class FileCategory(StrEnum):
    MAIN_CONTRACT = "main_contract"
    ENDORSEMENT = "endorsement"
    ATTACHMENT = "attachment"
    IMAGE = "image"


class ArchiveStatus(StrEnum):
    PENDING_ARCHIVE = "pending_archive"
    PENDING_CORRECTION = "pending_correction"
    ARCHIVED = "archived"
    VOIDED = "voided"


class StatusAction(StrEnum):
    """状态流转动作；REGISTER 仅用于登记时的初始流转记录，不是可执行动作。"""

    REGISTER = "register"
    ARCHIVE = "archive"
    RETURN_CORRECTION = "return_correction"
    RESUBMIT = "resubmit"
    RETURN_TO_PENDING = "return_to_pending"
    VOID = "void"


class AuditAction(StrEnum):
    REGISTER = "register"
    LOGIN_SUCCESS = "login_success"
    LOGIN_FAILURE = "login_failure"
    PASSWORD_CHANGE = "password_change"
    USER_CREATE = "user_create"
    USER_UPDATE = "user_update"
    USER_APPROVE = "user_approve"
    USER_RESET_PASSWORD = "user_reset_password"
    ROLE_PERMISSIONS_UPDATE = "role_permissions_update"
    PRODUCT_CREATE = "product_create"
    PRODUCT_UPDATE = "product_update"
    PRODUCT_STATUS = "product_status"
    POLICY_REGISTER = "policy_register"
    POLICY_UPDATE = "policy_update"
    ARCHIVE_UPLOAD = "archive_upload"
    ARCHIVE_UPDATE = "archive_update"
    ARCHIVE_STATUS = "archive_status"
    ARCHIVE_DELETE = "archive_delete"
    FILE_PREVIEW = "file_preview"
    FILE_DOWNLOAD = "file_download"
    STATS_EXPORT = "stats_export"


class AuditResult(StrEnum):
    SUCCESS = "success"
    FAILURE = "failure"


class AuditResourceType(StrEnum):
    AUTH = "auth"
    USER = "user"
    ROLE = "role"
    PRODUCT = "product"
    POLICY = "policy"
    ARCHIVE = "archive"
    FILE = "file"
    CUSTOMER = "customer"

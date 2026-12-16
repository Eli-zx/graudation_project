"""合同档案上传接口的请求元数据与响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import FileCategory, StatusAction
from app.schemas.policy import CustomerBrief, PolicyProductBrief


class UploadMetadata(BaseModel):
    """multipart 表单字段 metadata（JSON 数组）中的单条文件元数据。"""

    contract_name: str = Field(min_length=1, max_length=200)
    category: FileCategory
    remark: str | None = Field(default=None, max_length=500)

    @field_validator("contract_name", mode="before")
    @classmethod
    def _strip_contract_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ArchiveOut(BaseModel):
    id: int
    policy_id: int
    contract_name: str
    category: str
    original_filename: str
    file_ext: str
    mime_type: str
    file_size: int
    sha256: str
    status: str
    registered_by: int
    registered_at: str
    archived_at: str | None
    remark: str | None
    created_at: str
    updated_at: str


class UpdateArchiveRequest(BaseModel):
    contract_name: str | None = Field(default=None, min_length=1, max_length=200)
    category: FileCategory | None = None
    remark: str | None = Field(default=None, max_length=500)

    @field_validator("contract_name", mode="before")
    @classmethod
    def _strip_contract_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class StatusChangeRequest(BaseModel):
    action: StatusAction
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("action")
    @classmethod
    def _reject_register(cls, value: StatusAction) -> StatusAction:
        if value is StatusAction.REGISTER:
            raise ValueError("不支持的状态流转动作")
        return value


class ArchivePolicyOut(BaseModel):
    id: int
    policy_number: str
    effective_date: str
    expiry_date: str
    remark: str | None


class StatusLogOut(BaseModel):
    action: str
    from_status: str | None
    to_status: str
    reason: str | None
    operator_id: int
    operator_name: str | None
    created_at: str


class ArchiveDetailOut(ArchiveOut):
    registered_by_name: str | None
    policy: ArchivePolicyOut
    product: PolicyProductBrief
    policyholder: CustomerBrief
    insured: CustomerBrief
    status_logs: list[StatusLogOut]


class ArchiveListItemOut(BaseModel):
    id: int
    policy_number: str
    contract_name: str
    category: str
    file_ext: str
    file_size: int
    status: str
    policyholder_name: str
    insured_name: str
    product_name: str
    registered_by_name: str | None
    registered_at: str
    archived_at: str | None
    can_preview: bool
    can_download: bool


class ArchiveListOut(BaseModel):
    items: list[ArchiveListItemOut]
    total: int
    page: int
    page_size: int


class RegistrarOut(BaseModel):
    user_id: int
    real_name: str

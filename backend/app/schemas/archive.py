"""合同档案上传接口的请求元数据与响应模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import FileCategory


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

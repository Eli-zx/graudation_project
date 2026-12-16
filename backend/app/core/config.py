"""应用配置：全部来自环境变量（开发环境可读取 backend/.env）。

密钥类字段不设默认值，缺失或格式非法时启动即失败（fail-fast），
避免使用弱默认密钥上线。
"""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """后端运行配置。字段名与 `.env.example` 中的环境变量一一对应（不区分大小写）。"""

    model_config = SettingsConfigDict(
        # 仓库根目录 .env（compose 与后端共用）；cwd=backend 时由 ../.env 读取
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "保险合同电子归档系统"
    environment: str = "development"

    # MySQL / Compose（后端本身只使用 DATABASE_URL，其余供 docker-compose 使用）
    mysql_root_password: str | None = None
    mysql_database: str | None = None
    mysql_user: str | None = None
    mysql_password: str | None = None
    database_url: str

    # MinIO
    minio_endpoint: str
    minio_bucket: str
    minio_secure: bool = False
    minio_root_user: str
    minio_root_password: str

    # 认证与敏感数据保护
    jwt_secret_key: str = Field(min_length=32)
    jwt_expire_minutes: int = Field(default=480, ge=1, le=1440)
    fernet_key: str
    id_hash_secret: str = Field(min_length=16)

    # 默认管理员（仅空库时由种子脚本使用）
    admin_username: str = "admin"
    admin_password: str

    # 前端、上传、日志
    cors_origins: str = "http://localhost:5173"
    max_upload_size_mb: int = Field(default=20, ge=1, le=100)
    log_level: str = "INFO"
    log_file: str = "logs/app.log"

    @field_validator("fernet_key")
    @classmethod
    def validate_fernet_key(cls, value: str) -> str:
        try:
            Fernet(value.encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("FERNET_KEY 不是合法的 Fernet 密钥") from exc
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    # pydantic-settings 运行时从环境变量注入必填字段，mypy 无插件时误报 call-arg
    return Settings()  # type: ignore[call-arg]

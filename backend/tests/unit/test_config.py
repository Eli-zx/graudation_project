"""配置加载与必填密钥 fail-fast 的单元测试。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings

_REQUIRED_ENV = {
    "DATABASE_URL": "mysql+asyncmy://u:p@localhost:3306/db",
    "MINIO_ENDPOINT": "localhost:9000",
    "MINIO_BUCKET": "bucket",
    "MINIO_ROOT_USER": "minio",
    "MINIO_ROOT_PASSWORD": "minio-secret",
    "JWT_SECRET_KEY": "j" * 32,
    "FERNET_KEY": "",
    "ID_HASH_SECRET": "h" * 16,
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "Admin#2026",
}


@pytest.fixture
def valid_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from cryptography.fernet import Fernet

    env = dict(_REQUIRED_ENV)
    env["FERNET_KEY"] = Fernet.generate_key().decode()
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def test_valid_settings_and_defaults(valid_env: None) -> None:
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.jwt_expire_minutes == 480
    assert settings.max_upload_size_bytes == 20 * 1024 * 1024
    assert settings.cors_origins_list == ["http://localhost:5173"]
    assert settings.environment == "development"


def test_cors_origins_parsed_to_list(valid_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "http://a.test, http://b.test ,")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    assert settings.cors_origins_list == ["http://a.test", "http://b.test"]


def test_missing_jwt_secret_fails_fast(valid_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_short_jwt_secret_rejected(valid_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "too-short")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_invalid_fernet_key_rejected(valid_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FERNET_KEY", "not-a-valid-fernet-key")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_upload_limit_bounds(valid_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]

    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "101")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_missing_admin_password_fails_fast(
    valid_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]

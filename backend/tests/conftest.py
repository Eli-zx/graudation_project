"""测试进程的默认环境变量（全部为虚构测试值，仅用于单元测试）。"""

from __future__ import annotations

import os

from cryptography.fernet import Fernet

_DEFAULTS = {
    "DATABASE_URL": (
        "mysql+asyncmy://archive:test@localhost:3306/insurance_archive_test?charset=utf8mb4"
    ),
    "MINIO_ENDPOINT": "localhost:9000",
    "MINIO_BUCKET": "insurance-archive-test",
    "MINIO_ROOT_USER": "test-minio",
    "MINIO_ROOT_PASSWORD": "test-minio-secret",
    "JWT_SECRET_KEY": "test-jwt-secret-key-0123456789abcdef",
    "FERNET_KEY": Fernet.generate_key().decode(),
    "ID_HASH_SECRET": "test-id-hash-secret-0123456789",
    "ADMIN_USERNAME": "admin",
    "ADMIN_PASSWORD": "TestAdmin#2026",
}

for _key, _value in _DEFAULTS.items():
    os.environ.setdefault(_key, _value)

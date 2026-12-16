"""安全工具单元测试：bcrypt、JWT、Fernet、HMAC 摘要。"""

from __future__ import annotations

import hashlib
import hmac as hmac_lib
import re
import time

import jwt as pyjwt
import pytest
from cryptography.fernet import Fernet

from app.core.security import (
    FernetCipher,
    IdNumberHasher,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.domain.errors import AuthError, ErrorCode, InfrastructureError

SECRET = "unit-test-jwt-secret-0123456789abcdef"


async def test_hash_password_bcrypt_roundtrip() -> None:
    hashed = await hash_password("Abcd1234!")

    assert hashed.startswith("$2b$12$")
    assert hashed != "Abcd1234!"
    assert await verify_password("Abcd1234!", hashed) is True
    assert await verify_password("Wrong-pass1", hashed) is False


async def test_verify_password_with_malformed_hash_returns_false() -> None:
    assert await verify_password("Abcd1234!", "not-a-bcrypt-hash") is False


def test_create_and_decode_access_token() -> None:
    before = int(time.time())
    token = create_access_token(42, secret_key=SECRET, expire_minutes=480)

    claims = decode_access_token(token, secret_key=SECRET)

    assert claims.user_id == 42
    assert abs(claims.iat - before) <= 5
    assert claims.exp - claims.iat == 480 * 60
    assert re.fullmatch(r"[0-9a-f]{32}", claims.jti)
    raw = pyjwt.decode(token, SECRET, algorithms=["HS256"])
    assert raw["sub"] == "42"
    assert set(raw) == {"sub", "iat", "exp", "jti"}


def test_tokens_have_unique_jti() -> None:
    first = decode_access_token(
        create_access_token(1, secret_key=SECRET, expire_minutes=10), secret_key=SECRET
    )
    second = decode_access_token(
        create_access_token(1, secret_key=SECRET, expire_minutes=10), secret_key=SECRET
    )

    assert first.jti != second.jti


def test_expired_token_rejected() -> None:
    token = create_access_token(1, secret_key=SECRET, expire_minutes=-1)

    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key=SECRET)

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_EXPIRED
    assert exc_info.value.http_status == 401


def test_wrong_secret_rejected() -> None:
    token = create_access_token(1, secret_key=SECRET, expire_minutes=10)

    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key="another-secret-key-0123456789abcdef")

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_INVALID


@pytest.mark.parametrize("token", ["not-a-jwt", "a.b.c", ""])
def test_malformed_token_rejected(token: str) -> None:
    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key=SECRET)

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_missing_required_claim_rejected() -> None:
    now = int(time.time())
    token = pyjwt.encode(
        {"sub": "1", "iat": now, "exp": now + 600}, SECRET, algorithm="HS256"
    )

    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key=SECRET)

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_non_integer_subject_rejected() -> None:
    now = int(time.time())
    token = pyjwt.encode(
        {"sub": "abc", "iat": now, "exp": now + 600, "jti": "j1"},
        SECRET,
        algorithm="HS256",
    )

    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key=SECRET)

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_other_algorithm_rejected() -> None:
    now = int(time.time())
    token = pyjwt.encode(
        {"sub": "1", "iat": now, "exp": now + 600, "jti": "j1"},
        "h" * 64,  # HS512 用足够长的密钥提交，避免测试告警
        algorithm="HS512",
    )

    with pytest.raises(AuthError) as exc_info:
        decode_access_token(token, secret_key=SECRET)

    assert exc_info.value.code == ErrorCode.AUTH_TOKEN_INVALID


def test_fernet_cipher_roundtrip_and_randomized_ciphertext() -> None:
    key = Fernet.generate_key().decode()
    cipher = FernetCipher(key)

    first = cipher.encrypt("360102199001011234")
    second = cipher.encrypt("360102199001011234")

    assert first != "360102199001011234"
    assert first != second  # Fernet 每次加密随机 IV
    assert cipher.decrypt(first) == "360102199001011234"
    assert cipher.decrypt(second) == "360102199001011234"


def test_fernet_cipher_tampered_or_wrong_key_raises_infrastructure_error() -> None:
    key = Fernet.generate_key().decode()
    cipher = FernetCipher(key)
    token = cipher.encrypt("360102199001011234")
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    other_cipher = FernetCipher(Fernet.generate_key().decode())

    with pytest.raises(InfrastructureError):
        cipher.decrypt(tampered)
    with pytest.raises(InfrastructureError):
        other_cipher.decrypt(token)


def test_id_number_hasher_deterministic_hmac_sha256() -> None:
    secret = "unit-test-id-hash-secret-0123456789"
    hasher = IdNumberHasher(secret)

    digest = hasher.hash("36010219900101123X")
    expected = hmac_lib.new(
        secret.encode("utf-8"), b"36010219900101123X", hashlib.sha256
    ).hexdigest()

    assert digest == expected
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert hasher.hash("36010219900101123X") == digest
    assert hasher.hash("360102199001011234") != digest
    assert IdNumberHasher("another-secret-0123456789").hash("36010219900101123X") != digest


def test_id_number_hasher_rejects_empty_secret() -> None:
    with pytest.raises(ValueError):
        IdNumberHasher("")

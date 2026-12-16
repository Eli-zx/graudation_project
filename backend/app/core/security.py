"""安全工具：bcrypt 密码哈希、JWT 令牌、Fernet 对称加密、HMAC 证件号摘要。

bcrypt 为 CPU 密集操作，经 anyio.to_thread.run_sync 放入线程池，避免阻塞事件循环。
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.domain.errors import AuthError, ErrorCode, InfrastructureError

_BCRYPT_ROUNDS = 12
_JWT_ALGORITHM = "HS256"


def _hash_password_sync(password: str) -> str:
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS))
    return hashed.decode("utf-8")


def _verify_password_sync(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        # 非 bcrypt 格式或超长输入：按校验失败处理，不抛底层异常
        return False


async def hash_password(password: str) -> str:
    return await anyio.to_thread.run_sync(_hash_password_sync, password)


async def verify_password(password: str, password_hash: str) -> bool:
    return await anyio.to_thread.run_sync(_verify_password_sync, password, password_hash)


@dataclass(frozen=True, slots=True)
class TokenClaims:
    user_id: int
    iat: int
    exp: int
    jti: str


def create_access_token(user_id: int, *, secret_key: str, expire_minutes: int) -> str:
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=expire_minutes)).timestamp()),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, secret_key, algorithm=_JWT_ALGORITHM)


def decode_access_token(token: str, *, secret_key: str) -> TokenClaims:
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "iat", "exp", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError(ErrorCode.AUTH_TOKEN_EXPIRED) from exc
    except jwt.InvalidTokenError as exc:
        raise AuthError(ErrorCode.AUTH_TOKEN_INVALID) from exc

    try:
        user_id = int(payload["sub"])
        iat = int(payload["iat"])
        exp = int(payload["exp"])
        jti = str(payload["jti"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AuthError(ErrorCode.AUTH_TOKEN_INVALID) from exc
    if not jti:
        raise AuthError(ErrorCode.AUTH_TOKEN_INVALID)
    return TokenClaims(user_id=user_id, iat=iat, exp=exp, jti=jti)


class FernetCipher:
    """敏感字段（客户证件号）对称加密；密钥来自环境变量 FERNET_KEY。"""

    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode("utf-8"))

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("utf-8")).decode("utf-8")
        except (InvalidToken, ValueError, TypeError) as exc:
            raise InfrastructureError("敏感数据解密失败") from exc


class IdNumberHasher:
    """证件号 HMAC-SHA256 摘要（确定性，用于精确检索与去重），密钥来自 ID_HASH_SECRET。"""

    def __init__(self, secret: str) -> None:
        if not secret:
            raise ValueError("ID_HASH_SECRET 不能为空")
        self._secret = secret.encode("utf-8")

    def hash(self, id_number: str) -> str:
        return hmac.new(self._secret, id_number.encode("utf-8"), hashlib.sha256).hexdigest()

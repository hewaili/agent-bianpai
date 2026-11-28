from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings


# ---------------- 密码 ----------------
def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# ---------------- JWT ----------------
def create_access_token(*, user_id: str, token_version: int, role: str) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "tv": token_version,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.jwt_expire_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])


# ---------------- AES-256-GCM 凭据加解密 ----------------
def _aes_key() -> bytes:
    return hashlib.sha256(settings.credential_aes_key.encode("utf-8")).digest()


def encrypt_secret(plain: str) -> str:
    aes = AESGCM(_aes_key())
    nonce = hashlib.md5(plain.encode("utf-8") + b"lingshu").digest()[:12]
    ct = aes.encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode("utf-8")


def decrypt_secret(cipher_text: str) -> str:
    raw = base64.b64decode(cipher_text)
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_aes_key()).decrypt(nonce, ct, None).decode("utf-8")


def mask_secret(secret: str | None) -> str:
    """仅返回脱敏状态，绝不返回明文凭据。"""
    if not secret:
        return "未配置"
    return f"已托管（{len(secret)} 字节，AES-256-GCM）"

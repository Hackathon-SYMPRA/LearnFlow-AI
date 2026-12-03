from datetime import datetime, timedelta, timezone
from typing import Any, List, Optional, Tuple, Union
import base64
import hashlib
import hmac
import secrets
import struct
import time
import urllib.parse
import uuid

import bcrypt
import jwt
from app.core.config import settings

# In-memory revoked token cache (backed by MongoDB in auth router/deps)
_revoked_token_hashes: set[str] = set()


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def mark_token_revoked(token: str) -> None:
    if token:
        _revoked_token_hashes.add(hash_token(token))


def is_token_revoked_in_memory(token: str) -> bool:
    return bool(token) and hash_token(token) in _revoked_token_hashes


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password or not isinstance(plain_password, str) or not isinstance(hashed_password, str):
        return False
    try:
        plain_bytes = plain_password.encode("utf-8")
        if len(plain_bytes) > 72:
            return False
        return bcrypt.checkpw(plain_bytes, hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def get_password_hash(password: str) -> str:
    if not isinstance(password, str) or not password:
        raise ValueError("Password must be a non-empty string")
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > 72:
        raise ValueError("Password exceeds maximum length of 72 bytes")
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password_bytes, salt).decode("utf-8")


def create_access_token(
    subject: Union[str, Any],
    expires_delta: Optional[timedelta] = None,
    token_version: int = 1,
    session_id: Optional[str] = None,
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "type": "access",
        "jti": str(uuid.uuid4()),
        "tv": int(token_version or 1),
    }
    if session_id:
        to_encode["sid"] = session_id
    return jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_refresh_token(
    subject: Union[str, Any],
    expires_delta: Optional[timedelta] = None,
    token_version: int = 1,
    session_id: Optional[str] = None,
    remember_me: bool = False,
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        days = settings.REMEMBER_ME_REFRESH_DAYS if remember_me else settings.REFRESH_TOKEN_EXPIRE_DAYS
        expire = datetime.now(timezone.utc) + timedelta(days=days)
    to_encode = {
        "exp": expire,
        "sub": str(subject),
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "tv": int(token_version or 1),
        "rm": bool(remember_me),
    }
    if session_id:
        to_encode["sid"] = session_id
    return jwt.encode(to_encode, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def create_purpose_token(
    subject: Union[str, Any],
    purpose: str,
    expires_minutes: int = 15,
    extra: Optional[dict] = None,
) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=expires_minutes)
    payload = {
        "exp": expire,
        "sub": str(subject),
        "type": purpose,
        "jti": str(uuid.uuid4()),
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


# RFC 6238 TOTP (Google Authenticator / Authy compatible)
def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at(secret: str, counter: int, digits: int = 6) -> str:
    padded = secret.upper() + "=" * ((8 - len(secret) % 8) % 8)
    key = base64.b32decode(padded, casefold=True)
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10**digits)).zfill(digits)


def verify_totp_code(secret: str, code: str, window: int = 1) -> bool:
    if not secret or not code or not code.isdigit() or len(code) != 6:
        return False
    step = int(time.time() // 30)
    for delta in range(-window, window + 1):
        try:
            expected = _totp_at(secret, step + delta)
            if hmac.compare_digest(expected, code):
                return True
        except Exception:
            return False
    return False


def build_otpauth_uri(secret: str, email: str, issuer: str = "LearnFlow AI") -> str:
    label = urllib.parse.quote(f"{issuer}:{email}")
    iss = urllib.parse.quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def generate_backup_codes(count: int = 8) -> Tuple[List[str], List[str]]:
    plain = [f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}" for _ in range(count)]
    hashed = [hash_token(c.replace("-", "").upper()) for c in plain]
    return plain, hashed

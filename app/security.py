import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import Settings

TokenType = Literal["access", "refresh"]

_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


@dataclass(frozen=True)
class TokenClaims:
    user_id: uuid.UUID
    session_id: str
    jti: str
    token_type: TokenType
    expires_at: datetime


def create_token(
    settings: Settings,
    *,
    user_id: uuid.UUID,
    session_id: str,
    token_type: TokenType,
    jti: str | None = None,
) -> tuple[str, str]:
    now = datetime.now(UTC)
    ttl = (
        timedelta(minutes=settings.access_token_ttl_minutes)
        if token_type == "access"
        else timedelta(days=settings.refresh_token_ttl_days)
    )
    token_jti = jti or uuid.uuid4().hex
    payload = {
        "sub": str(user_id),
        "sid": session_id,
        "jti": token_jti,
        "typ": token_type,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm), token_jti


def decode_token(settings: Settings, token: str, expected: TokenType) -> TokenClaims | None:
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "sid", "jti", "typ", "exp"]},
        )
        if payload["typ"] != expected:
            return None
        return TokenClaims(
            user_id=uuid.UUID(payload["sub"]),
            session_id=payload["sid"],
            jti=payload["jti"],
            token_type=expected,
            expires_at=datetime.fromtimestamp(payload["exp"], tz=UTC),
        )
    except (jwt.PyJWTError, ValueError):
        return None

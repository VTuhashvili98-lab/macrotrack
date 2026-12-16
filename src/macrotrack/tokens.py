from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe

import jwt

from macrotrack.config import JWT_ALGORITHM, MAX_INT32, get_auth_settings


def create_access_token(
    user_id: int, *, session_expires_at: datetime | None = None
) -> str:
    settings = get_auth_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.access_token_expire_minutes)
    if session_expires_at is not None:
        expires_at = min(expires_at, session_expires_at)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": expires_at,
        "token_type": "access",
    }
    return jwt.encode(
        payload=payload,
        key=settings.jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )


def decode_access_token(token: str) -> int | None:
    settings = get_auth_settings()
    try:
        payload = jwt.decode(
            jwt=token,
            key=settings.jwt_secret_key.get_secret_value(),
            algorithms=[JWT_ALGORITHM],
            options={
                "require": ["sub", "iat", "exp", "token_type"],
            },
        )
    except jwt.InvalidTokenError:
        return None

    if payload["token_type"] != "access":
        return None

    try:
        user_id = int(payload["sub"])
    except ValueError, TypeError:
        return None

    if not 1 <= user_id <= MAX_INT32:
        return None

    return user_id


def generate_refresh_token() -> str:
    return token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()

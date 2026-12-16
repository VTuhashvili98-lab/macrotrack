import re
from datetime import datetime, timezone
from math import ceil
from secrets import compare_digest
from typing import Annotated, Literal

from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from macrotrack.config import (
    REFRESH_COOKIE_HTTPONLY,
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    REFRESH_COOKIE_SAMESITE,
    get_auth_settings,
)
from macrotrack.database import get_session
from macrotrack.models.user import User
from macrotrack.services.rate_limit import increment_counter
from macrotrack.tokens import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def require_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> None:
    expected_key = get_auth_settings().admin_api_key.get_secret_value()

    if credentials is None or not compare_digest(
        credentials.credentials.encode(), expected_key.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid administrator credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_current_user(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    session: Annotated[Session, Depends(get_session)],
) -> User:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise credentials_exception

    token = credentials.credentials
    user_id = decode_access_token(token)

    if user_id is None:
        raise credentials_exception

    user = session.get(User, user_id)

    if user is None:
        raise credentials_exception

    return user


def require_csrf_header(
    x_csrf_protection: Annotated[str | None, Header()] = None,
) -> None:
    if x_csrf_protection != "1":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid CSRF protection header",
        )


def _require_ip_rate_limit(
    request: Request,
    *,
    action: Literal["login", "registration", "refresh"],
    limit: int,
    window_seconds: int,
) -> None:
    unavailable = f"{action.capitalize()} temporarily unavailable"
    if request.client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=unavailable,
            headers={"Cache-Control": "no-store"},
        )

    # Never trust client-supplied forwarding headers here. Trusted proxy
    # configuration is responsible for setting the ASGI client address.
    key = f"rate_limit:{action}:ip:{request.client.host}"
    try:
        attempts = increment_counter(key, window_seconds)
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=unavailable,
            headers={"Cache-Control": "no-store"},
        ) from exc

    if attempts > limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many {action} requests",
            headers={
                "Retry-After": str(window_seconds),
                "Cache-Control": "no-store",
            },
        )


def require_login_rate_limit(request: Request) -> None:
    settings = get_auth_settings()
    _require_ip_rate_limit(
        request,
        action="login",
        limit=settings.login_rate_limit,
        window_seconds=settings.login_rate_window_seconds,
    )


def require_registration_rate_limit(request: Request) -> None:
    settings = get_auth_settings()
    _require_ip_rate_limit(
        request,
        action="registration",
        limit=settings.registration_rate_limit,
        window_seconds=settings.registration_rate_window_seconds,
    )


def require_refresh_rate_limit(request: Request) -> None:
    settings = get_auth_settings()
    _require_ip_rate_limit(
        request,
        action="refresh",
        limit=settings.refresh_rate_limit,
        window_seconds=settings.refresh_rate_window_seconds,
    )


def set_refresh_cookie(
    response: Response, token: str, *, expires_at: datetime | None = None
) -> None:
    settings = get_auth_settings()
    max_age = settings.refresh_token_expire_days * 24 * 60 * 60
    if expires_at is not None:
        remaining = ceil((expires_at - datetime.now(timezone.utc)).total_seconds())
        max_age = max(0, min(max_age, remaining))
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        httponly=REFRESH_COOKIE_HTTPONLY,
        secure=settings.refresh_cookie_secure,
        samesite=REFRESH_COOKIE_SAMESITE,
        max_age=max_age,
        path=REFRESH_COOKIE_PATH,
    )
    response.headers["Cache-Control"] = "no-store"


def delete_refresh_cookie(response: Response) -> None:
    settings = get_auth_settings()
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=REFRESH_COOKIE_PATH,
        httponly=REFRESH_COOKIE_HTTPONLY,
        secure=settings.refresh_cookie_secure,
        samesite=REFRESH_COOKIE_SAMESITE,
    )
    response.headers["Cache-Control"] = "no-store"


def get_optional_refresh_token_from_cookie(
    refresh_token: Annotated[str | None, Cookie(alias=REFRESH_COOKIE_NAME)] = None,
) -> str | None:
    if (
        refresh_token is None
        or re.fullmatch(r"[A-Za-z0-9_-]{43}", refresh_token) is None
    ):
        return None

    return refresh_token


def get_refresh_token_from_cookie(
    refresh_token: Annotated[
        str | None, Depends(get_optional_refresh_token_from_cookie)
    ],
) -> str:
    if refresh_token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    return refresh_token

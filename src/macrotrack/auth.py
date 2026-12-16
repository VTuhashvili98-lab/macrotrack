import re
from secrets import compare_digest
from typing import Annotated

from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.exceptions import RedisError
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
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


def require_login_rate_limit(request: Request) -> None:
    if request.client is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login temporarily unavailable",
        )

    settings = get_auth_settings()
    key = f"rate_limit:login:ip:{request.client.host}"

    try:
        attempts = increment_counter(key, settings.login_rate_window_seconds)
    except RedisError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Login temporarily unavailable",
            headers={"Cache-Control": "no-store"},
        ) from exc

    if attempts > settings.login_rate_limit:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login requests",
            headers={
                "Retry-After": str(settings.login_rate_window_seconds),
                "Cache-Control": "no-store",
            },
        )


def set_refresh_cookie(response: Response, token: str) -> None:
    settings = get_auth_settings()
    response.set_cookie(
        key="refresh_token",
        value=token,
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path="/auth",
    )
    response.headers["Cache-Control"] = "no-store"


def delete_refresh_cookie(response: Response) -> None:
    settings = get_auth_settings()
    response.delete_cookie(
        key="refresh_token",
        path="/auth",
        httponly=True,
        secure=settings.refresh_cookie_secure,
        samesite="lax",
    )
    response.headers["Cache-Control"] = "no-store"


def get_optional_refresh_token_from_cookie(
    refresh_token: Annotated[str | None, Cookie()] = None,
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

from fastapi import APIRouter, HTTPException, Response, status

from macrotrack.auth import (
    delete_refresh_cookie,
    set_refresh_cookie,
)
from macrotrack.database import write_transaction
from macrotrack.dependencies import (
    DatabaseSession,
    OptionalRefreshTokenCookie,
    RefreshTokenCookie,
    csrf_required,
    login_rate_limit,
    refresh_rate_limit,
)
from macrotrack.schemas.token import TokenResponse
from macrotrack.schemas.user import UserLogin
from macrotrack.services.tokens import (
    revoke_refresh_token,
    rotate_refresh_token,
    start_auth_session,
)
from macrotrack.services.users import authenticate_user

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[csrf_required, login_rate_limit],
)
def login(
    user_data: UserLogin,
    response: Response,
    session: DatabaseSession,
) -> TokenResponse:
    with write_transaction(session):
        user = authenticate_user(
            session=session,
            username=user_data.username,
            password=user_data.password,
        )

        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        tokens = start_auth_session(session, user.id)

    set_refresh_cookie(
        response, tokens.refresh_token, expires_at=tokens.refresh_expires_at
    )

    return TokenResponse(access_token=tokens.access_token)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[csrf_required, refresh_rate_limit],
)
def refresh(
    response: Response,
    session: DatabaseSession,
    refresh_token: RefreshTokenCookie,
) -> TokenResponse:
    with write_transaction(session):
        tokens = rotate_refresh_token(session, refresh_token)

    # Replay detection may have revoked the family. Commit before returning 401.
    if tokens is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    set_refresh_cookie(
        response, tokens.refresh_token, expires_at=tokens.refresh_expires_at
    )

    return TokenResponse(access_token=tokens.access_token)


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[csrf_required],
)
def logout(
    session: DatabaseSession,
    refresh_token: OptionalRefreshTokenCookie,
) -> Response:
    if refresh_token is not None:
        with write_transaction(session):
            revoke_refresh_token(session, refresh_token)

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    delete_refresh_cookie(response)
    return response

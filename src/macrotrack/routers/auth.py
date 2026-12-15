from fastapi import APIRouter, HTTPException, Response, status

from macrotrack.auth import (
    delete_refresh_cookie,
    set_refresh_cookie,
)
from macrotrack.dependencies import (
    DatabaseSession,
    OptionalRefreshTokenCookie,
    RefreshTokenCookie,
    csrf_required,
    login_rate_limit,
)
from macrotrack.schemas.token import TokenResponse
from macrotrack.schemas.user import UserLogin
from macrotrack.services.tokens import (
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
)
from macrotrack.services.users import authenticate_user
from macrotrack.tokens import create_access_token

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

    access_token = create_access_token(user.id)
    refresh_token = issue_refresh_token(session, user.id)

    session.commit()

    set_refresh_cookie(response, refresh_token)

    return TokenResponse(access_token=access_token)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    dependencies=[csrf_required],
)
def refresh(
    response: Response,
    session: DatabaseSession,
    refresh_token: RefreshTokenCookie,
) -> TokenResponse:
    tokens = rotate_refresh_token(session, refresh_token)

    if tokens is None:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    access_token, new_refresh_token = tokens

    session.commit()
    set_refresh_cookie(response, new_refresh_token)

    return TokenResponse(access_token=access_token)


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
        revoke_refresh_token(session, refresh_token)
        session.commit()

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    delete_refresh_cookie(response)
    return response

from fastapi import APIRouter, HTTPException, status

from macrotrack.dependencies import (
    CurrentUser,
    DatabaseSession,
    no_store,
    registration_rate_limit,
)
from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate, UserRead
from macrotrack.services.users import UsernameAlreadyExistsError, register_user

router = APIRouter(prefix="/users", tags=["Users"], dependencies=[no_store])


@router.post(
    "",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[registration_rate_limit],
)
def create_user(
    user_data: UserCreate,
    session: DatabaseSession,
) -> User:
    try:
        user = register_user(session=session, user_data=user_data)
        return user
    except UsernameAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken",
        ) from exc


@router.get("/me", response_model=UserRead)
def get_me(user: CurrentUser) -> User:
    return user

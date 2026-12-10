import re

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate
from macrotrack.security import hash_password, verify_password


class UsernameAlreadyExistsError(Exception):
    pass


def register_user(session: Session, user_data: UserCreate) -> User:

    existing_user = session.scalar(
        select(User).where(func.lower(User.username) == user_data.username.lower())
    )

    if existing_user is not None:
        raise UsernameAlreadyExistsError("Username already taken")

    password_hash = hash_password(user_data.password)

    user = User(username=user_data.username, password_hash=password_hash)

    try:
        session.add(user)
        session.commit()
    except IntegrityError as exc:
        session.rollback()

        diag = getattr(exc.orig, "diag", None)
        constraint_name = getattr(diag, "constraint_name", None)

        if constraint_name == "uq_users_username_lower":
            raise UsernameAlreadyExistsError("Username already taken") from exc

        raise

    session.refresh(user)

    return user


def authenticate_user(
    session: Session,
    username: str,
    password: str,
) -> User | None:
    if re.fullmatch(r"[A-Za-z0-9_]{3,30}", username) is None:
        return None

    user = session.scalar(
        select(User).where(func.lower(User.username) == username.lower())
    )

    if user is None:
        return None

    if not verify_password(password, user.password_hash):
        return None

    return user

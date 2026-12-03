import pytest
from sqlalchemy.orm import Session

from macrotrack.schemas.user import UserCreate
from macrotrack.security import verify_password
from macrotrack.services.users import (
    UsernameAlreadyExistsError,
    authenticate_user,
    register_user,
)


def test_register_user_success(db_session: Session) -> None:
    user_data = UserCreate(
        username="TestUser_123",
        password="MyPassword123",
    )

    user = register_user(db_session, user_data)

    assert user.id is not None
    assert user.username == "TestUser_123"
    assert user.password_hash != user_data.password
    assert verify_password(user_data.password, user.password_hash)


def test_register_user_duplicate_username(db_session: Session) -> None:
    first_user = UserCreate(
        username="Alex123",
        password="Password123",
    )

    second_user = UserCreate(
        username="Alex123",
        password="AnotherPassword456",
    )

    register_user(db_session, first_user)

    with pytest.raises(UsernameAlreadyExistsError):
        register_user(db_session, second_user)


def test_register_user_case_insensitive_username(db_session: Session) -> None:
    first_user = UserCreate(
        username="Alex123",
        password="Password123",
    )

    second_user = UserCreate(
        username="alex123",
        password="AnotherPassword456",
    )

    register_user(db_session, first_user)

    with pytest.raises(UsernameAlreadyExistsError):
        register_user(db_session, second_user)


def test_register_different_users(db_session: Session) -> None:
    first_user_data = UserCreate(
        username="Alex123",
        password="Password123",
    )

    second_user_data = UserCreate(
        username="Bob456",
        password="AnotherPassword456",
    )

    first_user = register_user(db_session, first_user_data)
    second_user = register_user(db_session, second_user_data)

    assert first_user.id is not None
    assert second_user.id is not None
    assert first_user.id != second_user.id
    assert first_user.username == "Alex123"
    assert second_user.username == "Bob456"


def test_authenticate_user_success(db_session: Session) -> None:
    user = register_user(
        db_session, UserCreate(username="Valeriy", password="12345678")
    )

    authorized_user = authenticate_user(db_session, user.username, "12345678")

    assert authorized_user is not None
    assert authorized_user.id == user.id


def test_authenticate_user_wrong_password(db_session: Session) -> None:
    user = register_user(
        db_session,
        UserCreate(
            username="Valeriy",
            password="12345678",
        ),
    )

    authorized_user = authenticate_user(
        db_session,
        user.username,
        "87654321",
    )

    assert authorized_user is None


def test_authenticate_user_not_found(db_session: Session) -> None:
    user = authenticate_user(
        db_session,
        username="nonexistent_user",
        password="12345678",
    )

    assert user is None


def test_authenticate_user_case_insensitive_username(
    db_session: Session,
) -> None:
    user = register_user(
        db_session,
        UserCreate(
            username="Alex123",
            password="Password123",
        ),
    )

    authorized_user = authenticate_user(
        db_session,
        username="alex123",
        password="Password123",
    )

    assert authorized_user is not None
    assert authorized_user.id == user.id
    assert authorized_user.username == "Alex123"

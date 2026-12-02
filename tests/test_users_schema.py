import pytest
from pydantic import ValidationError

from macrotrack.schemas.user import UserCreate


def test_password_too_short() -> None:
    with pytest.raises(ValidationError):
        UserCreate(username="Alex123", password="1234567")


def test_password_min_length() -> None:
    UserCreate(username="Alex123", password="12345678")


def test_password_max_length() -> None:
    UserCreate(username="Alex123", password="a" * 128)


def test_password_too_long() -> None:
    with pytest.raises(ValidationError):
        UserCreate(username="Alex123", password="a" * 129)

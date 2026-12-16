import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from macrotrack.config import JWT_ALGORITHM, get_auth_settings
from macrotrack.tokens import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
)


def _make_valid_payload() -> dict[str, str | datetime]:
    now = datetime.now(timezone.utc)

    return {
        "sub": "42",
        "iat": now,
        "exp": now + timedelta(minutes=get_auth_settings().access_token_expire_minutes),
        "token_type": "access",
    }


def test_create_access_token() -> None:
    token = create_access_token(user_id=42)
    token_info = jwt.decode(
        jwt=token,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithms=[JWT_ALGORITHM],
    )

    assert token_info["sub"] == "42"
    assert token_info["token_type"] == "access"
    assert (
        token_info["exp"] - token_info["iat"]
        == get_auth_settings().access_token_expire_minutes * 60
    )


def test_decode_access_token_success() -> None:
    token = create_access_token(user_id=42)
    user_id = decode_access_token(token=token)

    assert user_id == 42


def test_decode_access_token_expired() -> None:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": "42",
        "iat": now - timedelta(minutes=30),
        "exp": now - timedelta(minutes=15),
        "token_type": "access",
    }
    token = jwt.encode(
        payload=payload,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )
    user_id = decode_access_token(token=token)

    assert user_id is None


def test_decode_access_token_invalid_signature() -> None:
    payload = _make_valid_payload()

    token = jwt.encode(
        payload=payload,
        key=secrets.token_hex(32),
        algorithm=JWT_ALGORITHM,
    )

    assert decode_access_token(token) is None


def test_decode_access_token_invalid_format() -> None:
    token = "invalid_token"

    assert decode_access_token(token) is None


@pytest.mark.parametrize(
    "claim",
    ["sub", "iat", "exp", "token_type"],
)
def test_decode_access_token_missing_claim(claim: str) -> None:
    payload = _make_valid_payload()
    del payload[claim]

    token = jwt.encode(
        payload=payload,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    assert decode_access_token(token) is None


def test_decode_access_token_wrong_token_type() -> None:
    payload = _make_valid_payload()
    payload["token_type"] = "refresh"

    token = jwt.encode(
        payload=payload,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    assert decode_access_token(token) is None


def test_decode_access_token_invalid_subject() -> None:
    payload = _make_valid_payload()
    payload["sub"] = "hello"

    token = jwt.encode(
        payload=payload,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    assert decode_access_token(token) is None


@pytest.mark.parametrize("subject", ["0", "-42", "2147483648"])
def test_decode_access_token_out_of_range_subject(
    subject: str,
) -> None:
    payload = _make_valid_payload()
    payload["sub"] = subject

    token = jwt.encode(
        payload=payload,
        key=get_auth_settings().jwt_secret_key.get_secret_value(),
        algorithm=JWT_ALGORITHM,
    )

    assert decode_access_token(token) is None


def test_generate_refresh_token() -> None:
    refresh_token = generate_refresh_token()

    assert isinstance(refresh_token, str)
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", refresh_token) is not None


def test_generate_refresh_token_uniqueness() -> None:
    token_1 = generate_refresh_token()
    token_2 = generate_refresh_token()

    assert token_1 != token_2


def test_hash_refresh_token() -> None:
    token = "hello"
    expected_hash = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"

    assert hash_refresh_token(token) == expected_hash


def test_hash_refresh_token_deterministic() -> None:
    refresh_token = generate_refresh_token()
    hash_refresh_1 = hash_refresh_token(refresh_token)
    hash_refresh_2 = hash_refresh_token(refresh_token)

    assert hash_refresh_1 == hash_refresh_2


def test_hash_refresh_token_different_tokens() -> None:
    hash_1 = hash_refresh_token("hello")
    hash_2 = hash_refresh_token("bye")

    assert hash_1 != hash_2

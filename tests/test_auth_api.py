from datetime import datetime, timedelta, timezone
from secrets import token_hex

import jwt
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.testclient import TestClient

from macrotrack.models.token import RefreshToken
from macrotrack.models.user import User
from macrotrack.tokens import (
    JWT_ALGORITHM,
    JWT_SECRET_KEY,
    create_access_token,
    decode_access_token,
    hash_refresh_token,
)


def test_login_success(
    client: TestClient,
    db_session: Session,
) -> None:
    user_data = {
        "username": "Valeriy",
        "password": "12345678",
    }

    register_response = client.post("/users", json=user_data)

    assert register_response.status_code == 201

    user_id = register_response.json()["id"]

    response = client.post("/auth/login", json=user_data)

    assert response.status_code == 200

    data = response.json()

    access_token = data["access_token"]
    refresh_token = data["refresh_token"]

    assert isinstance(access_token, str)
    assert access_token
    assert data["token_type"] == "bearer"
    assert decode_access_token(access_token) == user_id

    assert isinstance(refresh_token, str)
    assert refresh_token

    token_hash = hash_refresh_token(refresh_token)

    stored_token = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )

    assert stored_token is not None
    assert stored_token.user_id == user_id
    assert stored_token.token_hash == token_hash
    assert stored_token.revoked_at is None


def test_login_wrong_password(client: TestClient) -> None:
    create_response = client.post(
        url="/users",
        json={
            "username": "Valeriy",
            "password": "12345678",
        },
    )

    assert create_response.status_code == 201

    auth_response = client.post(
        url="/auth/login",
        json={
            "username": "Valeriy",
            "password": "87654321",
        },
    )

    assert auth_response.status_code == 401
    assert auth_response.json() == {
        "detail": "Invalid username or password",
    }
    assert auth_response.headers["WWW-Authenticate"] == "Bearer"


def test_login_user_not_found(client: TestClient) -> None:
    auth_response = client.post(
        url="/auth/login",
        json={
            "username": "nonexistent_user",
            "password": "12345678",
        },
    )

    assert auth_response.status_code == 401
    assert auth_response.json() == {
        "detail": "Invalid username or password",
    }
    assert auth_response.headers["WWW-Authenticate"] == "Bearer"


def test_login_case_insensitive_username(
    client: TestClient,
) -> None:
    create_response = client.post(
        url="/users",
        json={
            "username": "Valeriy",
            "password": "12345678",
        },
    )

    assert create_response.status_code == 201
    create_user_id = create_response.json()["id"]

    auth_response = client.post(
        url="/auth/login",
        json={
            "username": "valeriy",
            "password": "12345678",
        },
    )

    assert auth_response.status_code == 200

    token = auth_response.json()["access_token"]

    assert decode_access_token(token) == create_user_id


@pytest.mark.parametrize(
    "username, password",
    [
        ("", "12345678"),
        ("Valeriy", ""),
        ("", ""),
    ],
)
def test_login_empty_credentials(
    client: TestClient,
    username: str,
    password: str,
) -> None:
    auth_response = client.post(
        url="/auth/login",
        json={
            "username": username,
            "password": password,
        },
    )

    assert auth_response.status_code == 422


@pytest.mark.parametrize(
    "field",
    ["username", "password"],
)
def test_login_missing_field(
    client: TestClient,
    field: str,
) -> None:
    user_data = {
        "username": "Valeriy",
        "password": "12345678",
    }

    del user_data[field]

    auth_response = client.post(
        url="/auth/login",
        json=user_data,
    )

    assert auth_response.status_code == 422


@pytest.mark.parametrize(
    "username, password",
    [
        ("a" * 257, "12345678"),
        ("Valeriy", "a" * 1025),
    ],
)
def test_login_credentials_too_long(
    client: TestClient,
    username: str,
    password: str,
) -> None:
    auth_response = client.post(
        url="/auth/login",
        json={
            "username": username,
            "password": password,
        },
    )

    assert auth_response.status_code == 422


@pytest.fixture
def registered_user_id(client: TestClient) -> int:
    response = client.post(
        "/users",
        json={"username": "Valeriy", "password": "12345678"},
    )

    assert response.status_code == 201

    return int(response.json()["id"])


def test_get_me_success(
    client: TestClient,
    registered_user_id: int,
) -> None:
    response_auth_user = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
    )

    assert response_auth_user.status_code == 200

    token = response_auth_user.json()["access_token"]

    response_me = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response_me.status_code == 200
    assert response_me.json() == {
        "id": registered_user_id,
        "username": "Valeriy",
    }


def test_get_me_without_token(client: TestClient) -> None:
    response_me = client.get("/users/me")

    assert response_me.status_code == 401
    assert response_me.json()["detail"] == "Invalid authentication credentials"
    assert response_me.headers["WWW-Authenticate"] == "Bearer"


def test_get_me_with_invalid_token(client: TestClient) -> None:
    response = client.get(
        "/users/me",
        headers={"Authorization": "Bearer invalid_token"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_get_me_with_expired_token(
    client: TestClient,
    registered_user_id: int,
) -> None:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(registered_user_id),
        "iat": now - timedelta(minutes=30),
        "exp": now - timedelta(minutes=15),
        "token_type": "access",
    }

    token = jwt.encode(
        payload=payload,
        key=JWT_SECRET_KEY,
        algorithm=JWT_ALGORITHM,
    )

    response = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_get_me_with_invalid_signature(
    client: TestClient,
    registered_user_id: int,
) -> None:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": str(registered_user_id),
        "iat": now,
        "exp": now + timedelta(minutes=15),
        "token_type": "access",
    }

    token = jwt.encode(
        payload=payload,
        key=token_hex(32),
        algorithm=JWT_ALGORITHM,
    )

    response = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_get_me_with_nonexistent_user(
    client: TestClient,
    db_session: Session,
) -> None:
    user_id = 2_147_483_647

    assert db_session.get(User, user_id) is None

    token = create_access_token(user_id)

    response = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_get_me_with_invalid_auth_scheme(
    client: TestClient,
    registered_user_id: int,
) -> None:
    token = create_access_token(registered_user_id)

    response = client.get(
        "/users/me",
        headers={"Authorization": f"Basic {token}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid authentication credentials"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_login_failure_does_not_issue_refresh_token(
    client: TestClient,
    db_session: Session,
    registered_user_id: int,
) -> None:
    response = client.post(
        "/auth/login",
        json={
            "username": "Valeriy",
            "password": "wrong_password",
        },
    )

    assert response.status_code == 401

    data = response.json()

    assert "access_token" not in data
    assert "refresh_token" not in data

    stored_token = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.user_id == registered_user_id
        )
    )

    assert stored_token is None
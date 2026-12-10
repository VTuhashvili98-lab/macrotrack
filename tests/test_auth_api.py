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

CSRF_HEADERS = {"X-CSRF-Protection": "1"}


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

    response = client.post(
        "/auth/login",
        headers=CSRF_HEADERS,
        json=user_data,
    )

    assert response.status_code == 200

    data = response.json()

    access_token = data["access_token"]
    refresh_token = response.cookies["refresh_token"]

    assert isinstance(access_token, str)
    assert access_token
    assert data["token_type"] == "bearer"
    assert "refresh_token" not in data
    assert response.headers["Cache-Control"] == "no-store"
    assert decode_access_token(access_token) == user_id

    assert isinstance(refresh_token, str)
    assert refresh_token
    assert refresh_token not in response.text

    cookie_header = response.headers["Set-Cookie"].lower()
    assert "httponly" in cookie_header
    assert "secure" in cookie_header
    assert "samesite=lax" in cookie_header
    assert "path=/auth" in cookie_header
    assert "max-age=2592000" in cookie_header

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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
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
        headers=CSRF_HEADERS,
        json={"username": "Valeriy", "password": "12345678"},
    )

    assert response_auth_user.status_code == 200

    token = response_auth_user.json()["access_token"]

    response_me = client.get(
        "/users/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response_me.status_code == 200
    assert "refresh_token" not in response_me.request.headers.get("Cookie", "")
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
        headers=CSRF_HEADERS,
        json={
            "username": "Valeriy",
            "password": "wrong_password",
        },
    )

    assert response.status_code == 401

    data = response.json()

    assert "access_token" not in data
    assert "refresh_token" not in data
    assert "Set-Cookie" not in response.headers

    stored_token = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.user_id == registered_user_id
        )
    )

    assert stored_token is None


def test_login_requires_csrf_header(client: TestClient) -> None:
    response = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
    )

    assert response.status_code == 403
    assert "Set-Cookie" not in response.headers


@pytest.fixture
def logged_in(client: TestClient, registered_user_id: int) -> str:
    response = client.post(
        "/auth/login",
        headers=CSRF_HEADERS,
        json={"username": "Valeriy", "password": "12345678"},
    )
    assert response.status_code == 200
    assert decode_access_token(response.json()["access_token"]) == registered_user_id
    return response.cookies["refresh_token"]


def test_refresh_success(
    client: TestClient,
    db_session: Session,
    registered_user_id: int,
    logged_in: str,
) -> None:
    response = client.post("/auth/refresh", headers=CSRF_HEADERS)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert "refresh_token" not in response.json()
    assert response.json()["token_type"] == "bearer"
    assert decode_access_token(response.json()["access_token"]) == registered_user_id

    new_token = response.cookies["refresh_token"]
    assert new_token != logged_in
    assert new_token not in response.text
    assert client.cookies["refresh_token"] == new_token
    assert "httponly" in response.headers["Set-Cookie"].lower()
    assert "secure" in response.headers["Set-Cookie"].lower()

    old_record = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(logged_in)
        )
    )
    new_record = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(new_token)
        )
    )

    assert old_record is not None
    assert old_record.revoked_at is not None
    assert new_record is not None
    assert new_record.user_id == registered_user_id
    assert new_record.revoked_at is None
    assert new_record.expires_at - new_record.created_at == timedelta(days=30)


def test_refresh_rejects_reused_token(
    client: TestClient,
    logged_in: str,
) -> None:
    response = client.post("/auth/refresh", headers=CSRF_HEADERS)
    assert response.status_code == 200
    new_token = response.cookies["refresh_token"]

    replay = client.post(
        "/auth/refresh",
        headers={**CSRF_HEADERS, "Cookie": f"refresh_token={logged_in}"},
    )

    assert replay.status_code == 401
    assert "Set-Cookie" not in replay.headers
    assert client.cookies["refresh_token"] == new_token


def test_refresh_rejects_expired_token(
    client: TestClient,
    db_session: Session,
    logged_in: str,
) -> None:
    record = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(logged_in)
        )
    )
    assert record is not None
    record.created_at = datetime.now(timezone.utc) - timedelta(days=31)
    record.expires_at = record.created_at + timedelta(days=30)
    db_session.commit()

    response = client.post("/auth/refresh", headers=CSRF_HEADERS)

    assert response.status_code == 401
    assert "Set-Cookie" not in response.headers


def test_refresh_without_cookie(client: TestClient) -> None:
    response = client.post("/auth/refresh", headers=CSRF_HEADERS)

    assert response.status_code == 401
    assert "Set-Cookie" not in response.headers


@pytest.mark.parametrize("token", ["malformed-secret", "A" * 43])
def test_refresh_with_invalid_cookie(client: TestClient, token: str) -> None:
    response = client.post(
        "/auth/refresh",
        headers={**CSRF_HEADERS, "Cookie": f"refresh_token={token}"},
    )

    assert response.status_code == 401
    assert token not in response.text
    assert "Set-Cookie" not in response.headers


def test_refresh_requires_csrf_header(
    client: TestClient,
    logged_in: str,
) -> None:
    response = client.post("/auth/refresh")

    assert response.status_code == 403
    assert "Set-Cookie" not in response.headers
    assert client.cookies["refresh_token"] == logged_in

    # Rejection must not consume the refresh token.
    assert client.post("/auth/refresh", headers=CSRF_HEADERS).status_code == 200

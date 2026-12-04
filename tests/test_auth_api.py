import pytest
from starlette.testclient import TestClient

from macrotrack.tokens import decode_access_token


def test_login_success(client: TestClient) -> None:
    user_data = {
        "username": "Valeriy",
        "password": "12345678",
    }

    create_response = client.post(
        url="/users",
        json=user_data
    )

    assert create_response.status_code == 201
    create_user_id = create_response.json()["id"]

    auth_response = client.post(
        url="/auth/login",
        json=user_data
    )

    assert auth_response.status_code == 200
    auth_response_data = auth_response.json()

    assert "access_token" in auth_response_data
    assert isinstance(auth_response_data["access_token"], str)
    assert auth_response_data["access_token"] != ""
    assert auth_response_data["token_type"] == "bearer"

    token = auth_response_data["access_token"]

    assert decode_access_token(token) == create_user_id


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
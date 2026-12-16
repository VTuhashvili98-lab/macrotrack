from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from macrotrack.models.user import User


def test_create_user_success(client: TestClient, db_session: Session) -> None:
    response = client.post(
        "/users",
        json={
            "username": "Valeriy",
            "password": "12345678",
        },
    )

    assert response.status_code == 201
    assert "id" in response.json()
    assert response.json()["username"] == "Valeriy"
    assert "password" not in response.json()
    assert "password_hash" not in response.json()

    user_id = response.json()["id"]
    user = db_session.get(User, user_id)

    assert user is not None
    assert user.username == "Valeriy"


def test_create_user_duplicate_username(client: TestClient) -> None:
    user_1 = {"username": "Valeriy", "password": "12345678"}
    user_2 = {"username": "Valeriy", "password": "123456789"}

    response_1 = client.post("/users", json=user_1)

    assert response_1.status_code == 201

    response_2 = client.post(
        "/users",
        json=user_2,
    )

    assert response_2.status_code == 409
    assert response_2.json() == {"detail": "Username already taken"}


def test_create_user_case_insensitive_username(client: TestClient) -> None:
    user_1 = {"username": "Valeriy", "password": "12345678"}
    user_2 = {"username": "valeriy", "password": "123456789"}

    response_1 = client.post(
        "/users",
        json=user_1,
    )

    assert response_1.status_code == 201

    response_2 = client.post(
        "/users",
        json=user_2,
    )

    assert response_2.status_code == 409
    assert response_2.json() == {"detail": "Username already taken"}


def test_create_user_invalid_password(client: TestClient, db_session: Session) -> None:
    response = client.post(
        "/users", json={"username": "Valeriy", "password": "1234567"}
    )

    assert response.status_code == 422

    user = db_session.scalar(select(User).where(User.username == "Valeriy"))

    assert user is None


def test_create_user_invalid_username(client: TestClient) -> None:
    response = client.post(
        "/users",
        json={
            "username": "Alex@123",
            "password": "12345678",
        },
    )

    assert response.status_code == 422
    assert "detail" in response.json()


def test_registration_rejects_extra_fields(
    client: TestClient, db_session: Session
) -> None:
    response = client.post(
        "/users",
        json={"username": "ExtraField", "password": "12345678", "role": "admin"},
    )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "role"]
    assert db_session.scalar(select(User).where(User.username == "ExtraField")) is None

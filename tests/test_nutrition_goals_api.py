from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.models.user import User
from macrotrack.tokens import create_access_token

URL = "/nutrition-goals"
TARGETS = {"calories": "3200", "protein": "160", "fat": "90", "carbs": "437.5"}
UPDATED = {"calories": "3000", "protein": "150", "fat": "80", "carbs": "420"}


@pytest.fixture
def goal_headers(db_session: Session) -> tuple[dict[str, str], dict[str, str]]:
    first = User(username="api_goal_first", password_hash="unused")
    second = User(username="api_goal_second", password_hash="unused")
    db_session.add_all([first, second])
    db_session.flush()
    first_id, second_id = first.id, second.id
    db_session.commit()
    return (
        {"Authorization": f"Bearer {create_access_token(first_id)}"},
        {"Authorization": f"Bearer {create_access_token(second_id)}"},
    )


def test_goal_crud(
    client: TestClient, goal_headers: tuple[dict[str, str], dict[str, str]]
) -> None:
    owner, _ = goal_headers
    response = client.put(URL, headers=owner, json=TARGETS)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    goal = response.json()
    assert set(goal) == {*TARGETS, "created_at", "updated_at"}
    assert all(Decimal(goal[key]) == Decimal(value) for key, value in TARGETS.items())

    response = client.get(URL, headers=owner)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json() == goal

    response = client.put(URL, headers=owner, json=UPDATED)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    updated = response.json()
    assert all(
        Decimal(updated[key]) == Decimal(value) for key, value in UPDATED.items()
    )
    assert updated["created_at"] == goal["created_at"]
    assert client.get(URL, headers=owner).json() == updated

    response = client.delete(URL, headers=owner)
    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get(URL, headers=owner).status_code == 404
    assert client.put(URL, headers=owner, json=TARGETS).status_code == 200


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_missing_goal(
    client: TestClient,
    goal_headers: tuple[dict[str, str], dict[str, str]],
    method: str,
) -> None:
    owner, _ = goal_headers
    response = client.request(method, URL, headers=owner)
    assert response.status_code == 404
    assert response.json() == {"detail": "Nutrition goal not found"}
    assert response.headers["Cache-Control"] == "no-store"


def test_goal_owner_isolation(
    client: TestClient, goal_headers: tuple[dict[str, str], dict[str, str]]
) -> None:
    owner, other = goal_headers
    response = client.put(URL, headers=owner, json=TARGETS)
    assert response.status_code == 200
    original = response.json()

    assert client.get(URL, headers=other).status_code == 404
    assert client.delete(URL, headers=other).status_code == 404
    response = client.put(URL, headers=other, json=UPDATED)
    assert response.status_code == 200
    assert client.get(URL, headers=other).json() == response.json()
    assert client.get(URL, headers=owner).json() == original
    assert client.delete(URL, headers=other).status_code == 204
    assert client.get(URL, headers=owner).json() == original


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_goal_requires_authentication(
    client: TestClient, method: str, headers: dict[str, str]
) -> None:
    response = client.request(
        method, URL, headers=headers, json=TARGETS if method == "PUT" else None
    )
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"calories": "3000"},
        {**TARGETS, "calories": "0"},
        {**TARGETS, "protein": "-1"},
        {**TARGETS, "fat": None},
        {**TARGETS, "carbs": "0.001"},
        {**TARGETS, "user_id": 42},
        {**TARGETS, "created_at": "2026-12-15T00:00:00Z"},
    ],
)
def test_invalid_goal_does_not_modify_existing_goal(
    client: TestClient,
    goal_headers: tuple[dict[str, str], dict[str, str]],
    payload: dict[str, object],
) -> None:
    owner, _ = goal_headers
    response = client.put(URL, headers=owner, json=TARGETS)
    assert response.status_code == 200
    original = response.json()

    response = client.put(URL, headers=owner, json=payload)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert isinstance(response.json()["detail"], list)
    assert client.get(URL, headers=owner).json() == original

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token

URL = "/nutrition-goals/progress"
PARAMS = {"day": "2026-12-15", "timezone_name": "Europe/Moscow"}
TARGETS = {"calories": "400", "protein": "20", "fat": "0", "carbs": "30"}


@pytest.fixture(autouse=True)
def known_goal_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fixed calendar dates in these tests must have a goal already in effect.
    monkeypatch.setattr(
        "macrotrack.services.nutrition_goals._now",
        lambda: datetime(2000, 1, 1, tzinfo=timezone.utc),
    )


@pytest.fixture
def progress_users(
    db_session: Session,
) -> tuple[dict[str, str], dict[str, str], int]:
    owner = User(username="api_progress_owner", password_hash="unused")
    other = User(username="api_progress_other", password_hash="unused")
    product = Product(
        name="API progress product",
        calories=Decimal("200"),
        protein=Decimal("10"),
        fat=Decimal("5"),
        carbs=Decimal("30"),
    )
    db_session.add_all([owner, other, product])
    db_session.flush()
    result = (
        {"Authorization": f"Bearer {create_access_token(owner.id)}"},
        {"Authorization": f"Bearer {create_access_token(other.id)}"},
        product.id,
    )
    db_session.commit()
    return result


def test_progress_lifecycle(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
) -> None:
    owner, other, product_id = progress_users
    assert (
        client.put("/nutrition-goals", headers=owner, json=TARGETS).status_code == 200
    )
    assert (
        client.put("/nutrition-goals", headers=other, json=TARGETS).status_code == 200
    )

    for headers, eaten_at in [
        (owner, "2026-12-14T21:00:00Z"),
        (owner, "2026-12-15T20:59:59Z"),
        (owner, "2026-12-14T20:59:59Z"),
        (owner, "2026-12-15T21:00:00Z"),
        (other, "2026-12-15T12:00:00Z"),
    ]:
        response = client.post(
            "/food-entries",
            headers=headers,
            json={"product_id": product_id, "grams": "100", "eaten_at": eaten_at},
        )
        assert response.status_code == 201

    response = client.get(URL, headers=owner, params=PARAMS)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()
    assert set(data) == {"start", "end", "goal_days", "period_days", *TARGETS}
    assert data["goal_days"] == data["period_days"] == 1
    assert datetime.fromisoformat(data["start"]) == datetime(
        2026, 12, 14, 21, tzinfo=timezone.utc
    )
    assert datetime.fromisoformat(data["end"]) == datetime(
        2026, 12, 15, 21, tzinfo=timezone.utc
    )
    expected = {
        "calories": (400, 400, 0, 100),
        "protein": (20, 20, 0, 100),
        "fat": (0, 10, -10, None),
        "carbs": (30, 60, -30, 200),
    }
    for nutrient, values in expected.items():
        assert set(data[nutrient]) == {"target", "consumed", "remaining", "percentage"}
        for field, value in zip(
            ("target", "consumed", "remaining", "percentage"), values, strict=True
        ):
            actual = data[nutrient][field]
            if value is None:
                assert actual is None
            else:
                assert isinstance(actual, str)
                assert Decimal(actual) == value

    response = client.get(URL, headers=other, params=PARAMS)
    assert response.status_code == 200
    assert Decimal(response.json()["calories"]["consumed"]) == 200

    response = client.put(
        "/nutrition-goals", headers=owner, json={**TARGETS, "calories": "800"}
    )
    assert response.status_code == 200
    response = client.get(URL, headers=owner, params=PARAMS)
    assert response.status_code == 200
    assert Decimal(response.json()["calories"]["percentage"]) == 50

    assert client.delete("/nutrition-goals", headers=owner).status_code == 204
    assert client.get(URL, headers=owner, params=PARAMS).status_code == 404


def test_empty_day(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
) -> None:
    owner, _, _ = progress_users
    assert (
        client.put("/nutrition-goals", headers=owner, json=TARGETS).status_code == 200
    )
    response = client.get(URL, headers=owner, params=PARAMS)
    assert response.status_code == 200
    for nutrient, target in TARGETS.items():
        data = response.json()[nutrient]
        assert Decimal(data["consumed"]) == 0
        assert Decimal(data["remaining"]) == Decimal(target)
        if Decimal(target) == 0:
            assert data["percentage"] is None
        else:
            assert Decimal(data["percentage"]) == 0


def test_missing_goal(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
) -> None:
    owner, other, _ = progress_users
    assert (
        client.put("/nutrition-goals", headers=other, json=TARGETS).status_code == 200
    )
    response = client.get(URL, headers=owner, params=PARAMS)
    assert response.status_code == 404
    assert response.json() == {"detail": "Nutrition goal not found"}
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
def test_requires_authentication(client: TestClient, headers: dict[str, str]) -> None:
    response = client.get(URL, headers=headers, params=PARAMS)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"day": PARAMS["day"]},
        {"timezone_name": PARAMS["timezone_name"]},
        {**PARAMS, "day": "invalid"},
        {**PARAMS, "period": "year"},
        {**PARAMS, "period": ""},
        {**PARAMS, "period": "month", "day": "9999-12-01"},
        {**PARAMS, "period": "week", "day": "9999-12-31"},
        {"period": "month", "day": "2011-12-01", "timezone_name": "Pacific/Apia"},
        {**PARAMS, "day": "2026-02-30"},
        {**PARAMS, "day": "0"},
        {**PARAMS, "day": "2026-12-15T00:00:00"},
        {"day": "0001-01-01", "timezone_name": "Europe/Moscow"},
        {"day": "2009-11-01", "timezone_name": "America/St_Johns"},
        {**PARAMS, "timezone_name": ""},
        {**PARAMS, "timezone_name": "a" * 256},
        {**PARAMS, "timezone_name": "Invalid/Zone"},
        {**PARAMS, "day": "9999-12-31"},
        {"day": "2011-12-30", "timezone_name": "Pacific/Apia"},
    ],
)
def test_invalid_parameters(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
    params: dict[str, str],
) -> None:
    owner, _, _ = progress_users
    assert (
        client.put("/nutrition-goals", headers=owner, json=TARGETS).status_code == 200
    )
    response = client.get(URL, headers=owner, params=params)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert "detail" in response.json()


@pytest.mark.parametrize("day, hours", [("2026-03-08", 23), ("2026-11-01", 25)])
def test_daylight_saving(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
    day: str,
    hours: int,
) -> None:
    owner, _, _ = progress_users
    assert (
        client.put("/nutrition-goals", headers=owner, json=TARGETS).status_code == 200
    )
    response = client.get(
        URL, headers=owner, params={"day": day, "timezone_name": "America/New_York"}
    )
    assert response.status_code == 200
    data = response.json()
    start = datetime.fromisoformat(data["start"]).astimezone(timezone.utc)
    end = datetime.fromisoformat(data["end"]).astimezone(timezone.utc)
    assert end - start == timedelta(hours=hours)


@pytest.mark.parametrize(
    ("day", "zone", "expected_start", "hours"),
    [
        ("2018-11-04", "America/Sao_Paulo", "2018-11-04T01:00:00-02:00", 23),
        ("2020-11-01", "America/Havana", "2020-11-01T00:00:00-04:00", 25),
    ],
)
def test_progress_at_midnight_transition(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
    day: str,
    zone: str,
    expected_start: str,
    hours: int,
) -> None:
    owner, _, product_id = progress_users
    assert (
        client.put("/nutrition-goals", headers=owner, json=TARGETS).status_code == 200
    )
    start = datetime.fromisoformat(expected_start).astimezone(timezone.utc)
    end = start + timedelta(hours=hours)
    for timestamp in (
        start - timedelta(microseconds=1),
        start,
        end - timedelta(microseconds=1),
        end,
    ):
        response = client.post(
            "/food-entries",
            headers=owner,
            json={
                "product_id": product_id,
                "grams": "100",
                "eaten_at": timestamp.isoformat(),
            },
        )
        assert response.status_code == 201

    response = client.get(
        URL, headers=owner, params={"day": day, "timezone_name": zone}
    )
    assert response.status_code == 200
    assert response.json()["start"] == expected_start
    assert datetime.fromisoformat(response.json()["end"]) == end
    assert Decimal(response.json()["calories"]["consumed"]) == 400


@pytest.mark.parametrize(
    ("period", "day", "first", "stop", "days"),
    [
        ("day", "2026-12-15", "2026-12-15", "2026-12-16", 1),
        ("week", "2027-01-03", "2026-12-28", "2027-01-04", 7),
        ("week", "2026-12-14", "2026-12-14", "2026-12-21", 7),
        ("month", "2024-02-29", "2024-02-01", "2024-03-01", 29),
        ("month", "2025-02-11", "2025-02-01", "2025-03-01", 28),
        ("month", "2026-04-01", "2026-04-01", "2026-05-01", 30),
        ("month", "2026-12-15", "2026-12-01", "2027-01-01", 31),
    ],
)
def test_calendar_progress(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
    period: str,
    day: str,
    first: str,
    stop: str,
    days: int,
) -> None:
    owner, other, product_id = progress_users
    params = {**PARAMS, "period": period, "day": day}
    assert client.get(URL, params=params).status_code == 401
    assert client.get(URL, headers=owner, params=params).status_code == 404
    goal = client.put("/nutrition-goals", headers=owner, json=TARGETS)
    assert goal.status_code == 200
    empty = client.get(URL, headers=owner, params=params).json()
    assert Decimal(empty["calories"]["consumed"]) == 0
    start = datetime.fromisoformat(f"{first}T00:00:00+03:00")
    end = datetime.fromisoformat(f"{stop}T00:00:00+03:00")
    tick = timedelta(microseconds=1)
    for headers, timestamp in [
        (owner, start - tick),
        (owner, start),
        (owner, end - tick),
        (owner, end),
        (other, start),
    ]:
        entry = {
            "product_id": product_id,
            "grams": "100",
            "eaten_at": timestamp.isoformat(),
        }
        response = client.post("/food-entries", headers=headers, json=entry)
        assert response.status_code == 201

    response = client.get(URL, headers=owner, params=params)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    data = response.json()
    assert datetime.fromisoformat(data["start"]) == start
    assert datetime.fromisoformat(data["end"]) == end
    if period == "day":
        assert data == client.get(URL, headers=owner, params=PARAMS).json()
    assert data["goal_days"] == data["period_days"] == days
    expected = {"calories": 400, "protein": 20, "fat": 10, "carbs": 60}
    for name, consumed in expected.items():
        target = Decimal(TARGETS[name]) * days
        nutrient = data[name]
        assert Decimal(nutrient["target"]) == target
        assert Decimal(nutrient["consumed"]) == consumed
        assert Decimal(nutrient["remaining"]) == target - consumed
        if target:
            assert Decimal(nutrient["percentage"]) == Decimal(consumed) / target * 100
        else:
            assert nutrient["percentage"] is None


@pytest.mark.parametrize(
    ("period", "day", "days", "delta"),
    [("week", "2026-03-08", 7, -1), ("month", "2026-11-01", 30, 1)],
)
def test_period_target_across_dst(
    client: TestClient,
    progress_users: tuple[dict[str, str], dict[str, str], int],
    period: str,
    day: str,
    days: int,
    delta: int,
) -> None:
    owner, _, _ = progress_users
    goal = client.put("/nutrition-goals", headers=owner, json=TARGETS)
    assert goal.status_code == 200
    params = {"period": period, "day": day, "timezone_name": "America/New_York"}
    data = client.get(URL, headers=owner, params=params).json()
    start = datetime.fromisoformat(data["start"])
    end = datetime.fromisoformat(data["end"])
    assert end - start == timedelta(days=days, hours=delta)
    assert Decimal(data["calories"]["target"]) == 400 * days

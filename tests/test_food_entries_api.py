from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import CheckViolation
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token

START = "2026-12-14T00:00:00+03:00"
END = "2026-12-15T00:00:00+03:00"
EATEN_AT = "2026-12-14T09:00:00+03:00"


@pytest.fixture
def diary_api_data(db_session: Session) -> tuple[dict[str, str], dict[str, str], int]:
    first = User(username="api_diary_first", password_hash="unused")
    second = User(username="api_diary_second", password_hash="unused")
    product = Product(
        name="API diary buckwheat",
        calories=Decimal("110"),
        protein=Decimal("4"),
        fat=Decimal("1"),
        carbs=Decimal("21"),
    )
    db_session.add_all([first, second, product])
    db_session.flush()
    first_id, second_id, product_id = first.id, second.id, product.id
    db_session.commit()

    return (
        {"Authorization": f"Bearer {create_access_token(first_id)}"},
        {"Authorization": f"Bearer {create_access_token(second_id)}"},
        product_id,
    )


def _payload(product_id: int, eaten_at: str = EATEN_AT) -> dict[str, int | str]:
    return {"product_id": product_id, "grams": "250", "eaten_at": eaten_at}


def _create_entry(client: TestClient, headers: dict[str, str], product_id: int) -> int:
    response = client.post("/food-entries", headers=headers, json=_payload(product_id))
    assert response.status_code == 201
    return int(response.json()["id"])


def test_diary_crud(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, _, product_id = diary_api_data
    response = client.post("/food-entries", headers=owner, json=_payload(product_id))
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    entry = response.json()
    assert entry["product_id"] == product_id
    assert entry["product_name"] == "API diary buckwheat"
    assert Decimal(entry["calories"]) == Decimal("275")
    assert Decimal(entry["protein"]) == Decimal("10")
    assert Decimal(entry["fat"]) == Decimal("2.5")
    assert Decimal(entry["carbs"]) == Decimal("52.5")

    url = f"/food-entries/{entry['id']}"
    response = client.get(url, headers=owner)
    assert response.status_code == 200
    assert response.json() == entry
    assert response.headers["Cache-Control"] == "no-store"

    response = client.patch(url, headers=owner, json={"grams": "125"})
    assert response.status_code == 200
    assert Decimal(response.json()["calories"]) == Decimal("137.5")
    assert response.json()["created_at"] == entry["created_at"]

    response = client.delete(url, headers=owner)
    assert response.status_code == 204
    assert response.content == b""
    assert client.get(url, headers=owner).status_code == 404


def test_list_only_owned_entries_in_period(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    _create_entry(client, other, product_id)
    response = client.post(
        "/food-entries", headers=owner, json=_payload(product_id, END)
    )
    assert response.status_code == 201

    response = client.get(
        "/food-entries",
        headers=owner,
        params={"start": START, "end": END},
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert [entry["id"] for entry in response.json()] == [entry_id]


def test_other_user_cannot_access_entry(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"

    assert client.get(url, headers=other).status_code == 404
    assert client.patch(url, headers=other, json={"grams": "10"}).status_code == 404
    assert client.delete(url, headers=other).status_code == 404

    response = client.get(url, headers=owner)
    assert response.status_code == 200
    assert Decimal(response.json()["grams"]) == Decimal("250")


@pytest.mark.parametrize("method", ["POST", "GET", "PATCH", "DELETE"])
def test_diary_requires_authentication(client: TestClient, method: str) -> None:
    if method == "POST":
        response = client.post("/food-entries", json=_payload(1))
    elif method == "GET":
        response = client.get("/food-entries", params={"start": START, "end": END})
        assert client.get("/food-entries/1").status_code == 401
        assert (
            client.get(
                "/food-entries/summary", params={"start": START, "end": END}
            ).status_code
            == 401
        )
    elif method == "PATCH":
        response = client.patch("/food-entries/1", json={"grams": "1"})
    else:
        response = client.delete("/food-entries/1")

    assert response.status_code == 401


@pytest.mark.parametrize("path", ["/food-entries", "/food-entries/summary"])
@pytest.mark.parametrize(
    "params",
    [
        {},
        {"start": START},
        {"start": END, "end": START},
        {"start": START, "end": START},
        {"start": "2026-12-14T00:00:00", "end": END},
    ],
)
def test_invalid_period(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    params: dict[str, str],
    path: str,
) -> None:
    owner, _, _ = diary_api_data
    response = client.get(path, headers=owner, params=params)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"

    if params in ({"start": END, "end": START}, {"start": START, "end": START}):
        assert response.json() == {"detail": "Start must be before end"}
    else:
        assert isinstance(response.json()["detail"], list)


def test_missing_product(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, _, product_id = diary_api_data
    response = client.post("/food-entries", headers=owner, json=_payload(2_147_483_647))
    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}

    entry_id = _create_entry(client, owner, product_id)
    response = client.patch(
        f"/food-entries/{entry_id}",
        headers=owner,
        json={"product_id": 2_147_483_647},
    )
    assert response.status_code == 404
    assert response.json() == {"detail": "Product not found"}


def test_invalid_data_and_id(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, _, product_id = diary_api_data
    response = client.post(
        "/food-entries", headers=owner, json={**_payload(product_id), "user_id": 42}
    )
    assert response.status_code == 422
    assert client.get("/food-entries/0", headers=owner).status_code == 422

    entry_id = _create_entry(client, owner, product_id)
    response = client.patch(
        f"/food-entries/{entry_id}", headers=owner, json={"grams": None}
    )
    assert response.status_code == 422


def test_product_used_in_diary_cannot_be_deleted(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
) -> None:
    owner, _, product_id = diary_api_data
    key = get_auth_settings().admin_api_key.get_secret_value()
    admin = {"Authorization": f"Bearer {key}"}
    entry_id = _create_entry(client, owner, product_id)

    response = client.delete(f"/products/{product_id}", headers=admin)
    assert response.status_code == 409
    assert response.json() == {"detail": "Product is used in food entries"}
    assert client.get(f"/food-entries/{entry_id}", headers=owner).status_code == 200

    assert client.delete(f"/food-entries/{entry_id}", headers=owner).status_code == 204
    assert client.delete(f"/products/{product_id}", headers=admin).status_code == 204


def test_summary_returns_only_owned_nutrients_in_period(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    _create_entry(client, owner, product_id)
    _create_entry(client, other, product_id)

    # The UTC instant is exactly the start of the requested +03:00 day.
    response = client.post(
        "/food-entries",
        headers=owner,
        json={
            **_payload(product_id, "2026-12-13T21:00:00Z"),
            "grams": "125.25",
        },
    )
    assert response.status_code == 201
    response = client.post(
        "/food-entries", headers=owner, json=_payload(product_id, END)
    )
    assert response.status_code == 201

    response = client.get(
        "/food-entries/summary",
        headers=owner,
        params={"start": START, "end": END},
    )
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert {key: Decimal(value) for key, value in response.json().items()} == {
        "calories": Decimal("412.775"),
        "protein": Decimal("15.01"),
        "fat": Decimal("3.7525"),
        "carbs": Decimal("78.8025"),
    }


def test_summary_returns_zeros_for_empty_period(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    _create_entry(client, other, product_id)
    response = client.get(
        "/food-entries/summary",
        headers=owner,
        params={"start": START, "end": END},
    )
    assert response.status_code == 200
    assert {key: Decimal(value) for key, value in response.json().items()} == {
        "calories": Decimal("0"),
        "protein": Decimal("0"),
        "fat": Decimal("0"),
        "carbs": Decimal("0"),
    }


def test_diary_pagination_preserves_order_and_owner(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    ids = [_create_entry(client, owner, product_id) for _ in range(3)]
    _create_entry(client, other, product_id)
    params: dict[str, str | int] = {"start": START, "end": END, "limit": 2}

    first = client.get("/food-entries", headers=owner, params=params)
    second = client.get("/food-entries", headers=owner, params={**params, "offset": 2})
    empty = client.get("/food-entries", headers=owner, params={**params, "offset": 3})
    assert first.status_code == second.status_code == empty.status_code == 200
    assert first.headers["Cache-Control"] == "no-store"
    assert [entry["id"] for entry in first.json()] == ids[:0:-1]
    assert [entry["id"] for entry in second.json()] == ids[:1]
    assert empty.json() == []

    summary = client.get(
        "/food-entries/summary",
        headers=owner,
        params={"start": START, "end": END},
    )
    assert summary.status_code == 200
    assert Decimal(summary.json()["calories"]) == Decimal("825")


@pytest.mark.parametrize(
    "page",
    [
        {"limit": 0},
        {"limit": -1},
        {"limit": 101},
        {"limit": "abc"},
        {"offset": -1},
        {"offset": 2_147_483_648},
        {"offset": "abc"},
    ],
)
def test_diary_rejects_invalid_pagination(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    page: dict[str, int | str],
) -> None:
    owner, _, _ = diary_api_data
    response = client.get(
        "/food-entries",
        headers=owner,
        params={"start": START, "end": END, **page},
    )
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path", ["/food-entries", "/food-entries/summary"])
def test_period_compares_absolute_instants(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    path: str,
) -> None:
    owner, _, _ = diary_api_data
    response = client.get(
        path,
        headers=owner,
        params={
            "start": "2026-11-01T01:45:00-04:00",
            "end": "2026-11-01T01:15:00-05:00",
        },
    )
    assert response.status_code == 200
    response = client.get(
        path,
        headers=owner,
        params={
            "start": "2026-11-01T01:15:00-05:00",
            "end": "2026-11-01T01:45:00-04:00",
        },
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Start must be before end"}


@pytest.mark.parametrize(
    "timestamp",
    [
        1760000000,
        "1760000000",
        "0001-01-01T00:00:00+01:00",
        "9999-12-31T23:59:59-01:00",
        "2026-12-15T09:00:00",
    ],
)
def test_create_and_update_reject_invalid_timestamps(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    timestamp: int | str,
) -> None:
    owner, _, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"
    original = client.get(url, headers=owner).json()

    response = client.post(
        "/food-entries",
        headers=owner,
        json={**_payload(product_id), "eaten_at": timestamp},
    )
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    response = client.patch(url, headers=owner, json={"eaten_at": timestamp})
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"
    assert client.get(url, headers=owner).json() == original


@pytest.mark.parametrize("path", ["/food-entries", "/food-entries/summary"])
@pytest.mark.parametrize(
    "params",
    [
        {"start": "1760000000", "end": END},
        {"start": START, "end": "1760000000"},
        {"start": "0001-01-01T00:00:00+01:00", "end": END},
        {"start": START, "end": "9999-12-31T23:59:59-01:00"},
        {"start": "2026-12-14T00:00:00+03:00", "end": "2026-12-13T21:00:00Z"},
    ],
)
def test_invalid_timestamp_boundaries(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    path: str,
    params: dict[str, str],
) -> None:
    owner, _, _ = diary_api_data
    response = client.get(path, headers=owner, params=params)
    assert response.status_code == 422
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    ("timestamp", "expected"),
    [
        ("0001-01-01T01:00:00+01:00", datetime.min.replace(tzinfo=timezone.utc)),
        (
            "9999-12-31T22:59:59.999999-01:00",
            datetime.max.replace(tzinfo=timezone.utc),
        ),
        (
            "2026-12-15T09:00:00+03:00",
            datetime(2026, 12, 15, 6, tzinfo=timezone.utc),
        ),
    ],
)
def test_timestamp_is_stored_and_returned_in_utc(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    timestamp: str,
    expected: datetime,
) -> None:
    owner, _, product_id = diary_api_data
    response = client.post(
        "/food-entries", headers=owner, json=_payload(product_id, timestamp)
    )
    assert response.status_code == 201
    data = response.json()
    actual = datetime.fromisoformat(data["eaten_at"])
    assert actual == expected
    assert actual.utcoffset() == timezone.utc.utcoffset(actual)
    fetched = client.get(f"/food-entries/{data['id']}", headers=owner)
    assert fetched.status_code == 200
    assert fetched.json()["eaten_at"] == data["eaten_at"]


@pytest.mark.parametrize("invalid_id", [True, False, "1", 1.0])
def test_strict_product_id(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    invalid_id: object,
) -> None:
    owner, _, product_id = diary_api_data
    payload = {**_payload(product_id), "product_id": invalid_id}
    response = client.post("/food-entries", headers=owner, json=payload)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "product_id"]

    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"
    response = client.patch(url, headers=owner, json={"product_id": invalid_id})
    assert response.status_code == 422
    # PATCH validation may append the union branch to the field location.
    errors = response.json()["detail"]
    assert any(
        error["loc"][:2] == ["body", "product_id"] and error["type"] == "int_type"
        for error in errors
    )
    assert client.get(url, headers=owner).json()["product_id"] == product_id


def test_diary_patch_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"][
        "FoodEntryUpdate"
    ]
    assert not schema.get("required")
    for field in ("product_id", "grams", "eaten_at", "meal_type"):
        prop = schema["properties"][field]
        assert "default" not in prop
        assert prop.get("type") != "null"
        assert all(item.get("type") != "null" for item in prop.get("anyOf", []))


@pytest.mark.parametrize("meal", ["breakfast", "lunch", "dinner", "snack"])
def test_meal_assignment(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    meal: str,
) -> None:
    owner, other, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"
    assert client.get(url, headers=owner).json()["meal_type"] == "unassigned"
    patch = {"meal_type": meal}
    assert client.patch(url, headers=other, json=patch).status_code == 404
    assert client.patch(url, headers=owner, json=patch).json()["meal_type"] == meal
    updated = client.patch(url, headers=owner, json={"grams": "100"})
    assert updated.json()["meal_type"] == meal
    reset = client.patch(url, headers=owner, json={"meal_type": "unassigned"})
    assert reset.json()["meal_type"] == "unassigned"


@pytest.mark.parametrize("invalid", ["brunch", "", None, 1])
def test_invalid_meal(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    invalid: object,
) -> None:
    owner, _, product_id = diary_api_data
    payload = {**_payload(product_id), "meal_type": invalid}
    assert client.post("/food-entries", headers=owner, json=payload).status_code == 422
    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"
    response = client.patch(url, headers=owner, json={"meal_type": invalid})
    assert response.status_code == 422
    assert client.get(url, headers=owner).json()["meal_type"] == "unassigned"


def test_meal_filter_and_totals(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    url = "/food-entries/summary/by-meal"
    period = {"start": START, "end": END}
    assert client.get(url, params=period).status_code == 401
    assert client.get(url, headers=owner, params=period).json() == []
    invalid = {"start": END, "end": START}
    assert client.get(url, headers=owner, params=invalid).status_code == 422
    ids = []
    for headers, meal, timestamp in [
        (owner, "breakfast", START),
        (owner, "breakfast", EATEN_AT),
        (owner, "lunch", EATEN_AT),
        (owner, "snack", END),
        (other, "breakfast", EATEN_AT),
    ]:
        payload = {**_payload(product_id, timestamp), "meal_type": meal}
        created = client.post("/food-entries", headers=headers, json=payload)
        assert created.status_code == 201
        assert created.json()["meal_type"] == meal
        ids.append(created.json()["id"])
    _create_entry(client, owner, product_id)

    params: dict[str, str | int] = {
        **period,
        "meal_type": "breakfast",
        "limit": 1,
        "offset": 1,
    }
    page = client.get("/food-entries", headers=owner, params=params)
    assert [row["id"] for row in page.json()] == [ids[0]]
    params["meal_type"] = "invalid"
    assert client.get("/food-entries", headers=owner, params=params).status_code == 422

    response = client.get(url, headers=owner, params=period)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    groups = response.json()
    assert [row["meal_type"] for row in groups] == ["breakfast", "lunch", "unassigned"]
    assert Decimal(groups[0]["calories"]) == 550
    total = client.get("/food-entries/summary", headers=owner, params=period).json()
    for field in ("calories", "protein", "fat", "carbs"):
        assert sum(Decimal(row[field]) for row in groups) == Decimal(total[field])


def test_meal_database_default_and_constraint(
    client: TestClient,
    db_session: Session,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
) -> None:
    owner, _, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    # Omitting the category still uses the database default.
    columns = (
        "user_id, product_id, grams, eaten_at, product_name, calories_per_100g, "
        "protein_per_100g, fat_per_100g, carbs_per_100g"
    )
    meal = db_session.scalar(
        text(
            f"INSERT INTO food_entries ({columns}) SELECT {columns} FROM food_entries "
            "WHERE id = :id RETURNING meal_type"
        ),
        {"id": entry_id},
    )
    assert meal == "unassigned"
    with pytest.raises(IntegrityError) as exc, db_session.begin_nested():
        db_session.execute(
            text("UPDATE food_entries SET meal_type = 'invalid' WHERE id = :id"),
            {"id": entry_id},
        )
    original = exc.value.orig
    assert isinstance(original, CheckViolation)
    assert original.diag.constraint_name == "ck_food_entries_meal_type"


COPY_URL = "/food-entries/copy"
COPY_TARGET = {"target_day": "2026-12-15", "timezone_name": "Europe/Moscow"}
COPY_DAY = {**COPY_TARGET, "scope": "day", "source_day": "2026-12-14"}
DESTINATION = {"start": END, "end": "2026-12-16T00:00:00+03:00"}


@pytest.mark.parametrize("scope, count", [("entry", 1), ("meal", 2), ("day", 3)])
def test_copy_scope(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    scope: str,
    count: int,
) -> None:
    owner, other, product_id = diary_api_data
    ids = []
    for headers, meal, timestamp in [
        (owner, "breakfast", START),
        (owner, "breakfast", EATEN_AT),
        (owner, "unassigned", EATEN_AT),
        (owner, "lunch", END),
        (other, "breakfast", START),
    ]:
        payload = {**_payload(product_id, timestamp), "meal_type": meal}
        created = client.post("/food-entries", headers=headers, json=payload)
        ids.append(created.json()["id"])

    request: dict[str, str | int]
    if scope == "entry":
        request = {**COPY_TARGET, "scope": scope, "entry_id": ids[0]}
    elif scope == "meal":
        request = {**COPY_DAY, "scope": scope, "meal_type": "breakfast"}
    else:
        request = {**COPY_DAY}
    response = client.post(COPY_URL, headers=owner, json=request)
    assert response.status_code == 201
    assert response.json() == {"copied_count": count}
    assert response.headers["Cache-Control"] == "no-store"
    entries = client.get("/food-entries", headers=owner, params=DESTINATION).json()
    assert len(entries) == count + 1
    assert ids[3] in {row["id"] for row in entries}
    copies = [row for row in entries if row["id"] not in ids]
    assert len(copies) == count
    expected = ["breakfast", "breakfast", "unassigned"]
    assert sorted(row["meal_type"] for row in copies) == expected[:count]
    assert all(row["product_id"] == product_id for row in copies)
    assert all(Decimal(row["grams"]) == 250 for row in copies)
    assert datetime.fromisoformat(copies[-1]["eaten_at"]) == datetime.fromisoformat(END)
    source = {"start": START, "end": END}
    old = client.get("/food-entries", headers=owner, params=source).json()
    assert {row["id"] for row in old} == set(ids[:3])


def test_copy_access_and_empty_sources(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    entry_id = _create_entry(client, other, product_id)
    assert client.post(COPY_URL, json=COPY_DAY).status_code == 401
    for payload in [
        COPY_DAY,
        {**COPY_DAY, "scope": "meal", "meal_type": "snack"},
        {**COPY_TARGET, "scope": "entry", "entry_id": entry_id},
    ]:
        response = client.post(COPY_URL, headers=owner, json=payload)
        assert response.status_code == 404
        assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize(
    "changes",
    [
        {"scope": "meal"},
        {"scope": "unknown"},
        {"scope": "meal", "meal_type": "brunch"},
        {"entry_id": 1},
        {"user_id": 1},
        {"target_day": "2026-12-14"},
        {"target_day": "2026-02-29"},
        {"timezone_name": "Unknown/Zone"},
    ],
)
def test_copy_validation(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    changes: dict[str, object],
) -> None:
    owner, _, _ = diary_api_data
    response = client.post(COPY_URL, headers=owner, json={**COPY_DAY, **changes})
    assert response.status_code == 422


def test_copy_dst(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, _, product_id = diary_api_data
    for hour in ("01", "02"):
        payload = _payload(product_id, f"2026-03-07T{hour}:30:00-05:00")
        created = client.post("/food-entries", headers=owner, json=payload)
        assert created.status_code == 201
    request = {
        "scope": "day",
        "source_day": "2026-03-07",
        "target_day": "2026-03-08",
        "timezone_name": "America/New_York",
    }
    assert client.post(COPY_URL, headers=owner, json=request).status_code == 422
    gap = {"start": "2026-03-08T05:00:00Z", "end": "2026-03-09T04:00:00Z"}
    assert client.get("/food-entries", headers=owner, params=gap).json() == []
    request["target_day"] = "2026-11-01"
    assert client.post(COPY_URL, headers=owner, json=request).status_code == 201
    fall = {"start": "2026-11-01T04:00:00Z", "end": "2026-11-02T05:00:00Z"}
    rows = client.get("/food-entries", headers=owner, params=fall).json()
    assert [datetime.fromisoformat(row["eaten_at"]).hour for row in rows] == [7, 5]


def test_analytics_includes_empty_days_and_only_owner_entries(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, other, product_id = diary_api_data
    for headers, timestamp in [
        (owner, "2026-12-13T20:59:59Z"),
        (owner, "2026-12-13T21:00:00Z"),
        (owner, "2026-12-14T20:59:59Z"),
        (other, "2026-12-14T21:00:00Z"),
        (owner, "2026-12-15T21:00:00Z"),
        (owner, "2026-12-16T21:00:00Z"),
    ]:
        response = client.post(
            "/food-entries", headers=headers, json=_payload(product_id, timestamp)
        )
        assert response.status_code == 201

    params = {
        "start": "2026-12-14",
        "end": "2026-12-17",
        "timezone_name": "Europe/Moscow",
    }
    response = client.get("/nutrition-analytics", headers=owner, params=params)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert all(data[key] == value for key, value in params.items())
    days = data["days"]
    assert [row["day"] for row in days] == ["2026-12-14", "2026-12-15", "2026-12-16"]
    portion = {"calories": 275, "protein": 10, "fat": 2.5, "carbs": 52.5}
    for key, amount in portion.items():
        assert [Decimal(row[key]) for row in days] == [2 * amount, 0, amount]
        assert Decimal(data["totals"][key]) == 3 * amount
        assert Decimal(data["averages"][key]) == amount


@pytest.mark.parametrize(
    ("start", "end", "last_second", "next_midnight"),
    [
        ("2026-03-08", "2026-03-09", "2026-03-09T03:59:59Z", "2026-03-09T04:00:00Z"),
        ("2026-11-01", "2026-11-02", "2026-11-02T04:59:59Z", "2026-11-02T05:00:00Z"),
    ],
)
def test_analytics_dst_boundaries(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    start: str,
    end: str,
    last_second: str,
    next_midnight: str,
) -> None:
    owner, _, product_id = diary_api_data
    for timestamp in (last_second, next_midnight):
        response = client.post(
            "/food-entries", headers=owner, json=_payload(product_id, timestamp)
        )
        assert response.status_code == 201

    params = {"start": start, "end": end, "timezone_name": "America/New_York"}
    response = client.get("/nutrition-analytics", headers=owner, params=params)
    assert response.status_code == 200
    assert Decimal(response.json()["totals"]["calories"]) == 275


def test_analytics_empty_leap_year_and_authentication(
    client: TestClient, diary_api_data: tuple[dict[str, str], dict[str, str], int]
) -> None:
    owner, _, _ = diary_api_data
    params = {"start": "2024-01-01", "end": "2025-01-01", "timezone_name": "UTC"}
    assert client.get("/nutrition-analytics", params=params).status_code == 401
    response = client.get("/nutrition-analytics", headers=owner, params=params)
    assert response.status_code == 200
    data = response.json()
    assert len(data["days"]) == 366
    assert data["days"][59]["day"] == "2024-02-29"
    assert all(Decimal(value) == 0 for value in data["averages"].values())


@pytest.mark.parametrize(
    ("start", "end", "zone"),
    [
        ("2026-01-01", "2026-01-01", "UTC"),
        ("2026-01-02", "2026-01-01", "UTC"),
        ("2024-01-01", "2025-01-02", "UTC"),
        ("2026-01-01T00:00:00Z", "2026-01-02", "UTC"),
        ("2026-01-01", "2026-01-02", "Invalid/Zone"),
        ("2011-12-29", "2012-01-01", "Pacific/Apia"),
    ],
)
def test_analytics_rejects_invalid_period(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    start: str,
    end: str,
    zone: str,
) -> None:
    owner, _, _ = diary_api_data
    params = {"start": start, "end": end, "timezone_name": zone}
    response = client.get("/nutrition-analytics", headers=owner, params=params)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("scope", ["entry", "meal", "day"])
def test_catalog_edits_preserve_diary_and_copies(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    scope: str,
) -> None:
    owner, _, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    url = f"/food-entries/{entry_id}"
    original = client.get(url, headers=owner).json()
    admin = {
        "Authorization": "Bearer "
        + get_auth_settings().admin_api_key.get_secret_value()
    }
    changed = {
        "name": "Revised product",
        "calories": 200,
        "protein": 20,
        "fat": 10,
        "carbs": 30,
    }
    assert (
        client.patch(f"/products/{product_id}", headers=admin, json=changed).status_code
        == 200
    )
    assert client.get(url, headers=owner).json() == original

    patch = {
        "grams": 100,
        "product_id": product_id,
        "meal_type": "lunch",
        "eaten_at": START,
    }
    updated = client.patch(url, headers=owner, json=patch).json()
    assert updated["product_name"] == original["product_name"]
    request: dict[str, str | int] = {**COPY_DAY}
    if scope == "entry":
        request = {**COPY_TARGET, "scope": "entry", "entry_id": entry_id}
    elif scope == "meal":
        request = {**COPY_DAY, "scope": "meal", "meal_type": "lunch"}
    assert client.post(COPY_URL, headers=owner, json=request).status_code == 201
    (copy,) = client.get("/food-entries", headers=owner, params=DESTINATION).json()
    assert copy["product_name"] == original["product_name"]
    period = {"start": START, "end": END}
    (meal,) = client.get(
        "/food-entries/summary/by-meal", headers=owner, params=period
    ).json()
    totals = client.get(
        "/nutrition-analytics",
        headers=owner,
        params={
            "start": "2026-12-14",
            "end": "2026-12-16",
            "timezone_name": "Europe/Moscow",
        },
    ).json()["totals"]
    for name, value in {"calories": 110, "protein": 4, "fat": 1, "carbs": 21}.items():
        assert (
            Decimal(updated[name])
            == Decimal(copy[name])
            == Decimal(meal[name])
            == value
        )
        assert Decimal(totals[name]) == 2 * value
    fresh = client.post(
        "/food-entries", headers=owner, json=_payload(product_id)
    ).json()
    assert fresh["product_name"] == changed["name"]
    assert Decimal(fresh["calories"]) == 500


@pytest.mark.parametrize(
    "field",
    [
        "product_name",
        "calories_per_100g",
        "protein_per_100g",
        "fat_per_100g",
        "carbs_per_100g",
    ],
)
def test_snapshot_fields_are_server_owned(
    client: TestClient,
    diary_api_data: tuple[dict[str, str], dict[str, str], int],
    field: str,
) -> None:
    owner, _, product_id = diary_api_data
    entry_id = _create_entry(client, owner, product_id)
    assert (
        client.post(
            "/food-entries", headers=owner, json={**_payload(product_id), field: "1"}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            f"/food-entries/{entry_id}", headers=owner, json={field: "1"}
        ).status_code
        == 422
    )

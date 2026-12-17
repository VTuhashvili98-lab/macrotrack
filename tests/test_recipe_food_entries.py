from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token

START = "2026-12-15T00:00:00Z"
END = "2026-12-16T00:00:00Z"
PERIOD = {"start": START, "end": END}
BODY = {"grams": "150", "eaten_at": START, "meal_type": "lunch"}

type RecipeSources = tuple[dict[str, str], dict[str, str], int, int]


@pytest.fixture(autouse=True)
def known_goal_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fixed calendar dates in these tests must have a goal already in effect.
    monkeypatch.setattr(
        "macrotrack.services.nutrition_goals._now",
        lambda: datetime(2000, 1, 1, tzinfo=timezone.utc),
    )


@pytest.fixture
def sources(client: TestClient, db_session: Session) -> RecipeSources:
    users = [
        User(username=f"recipe_diary_{i}", password_hash="unused") for i in range(2)
    ]
    product = Product(
        name="Recipe diary ingredient",
        calories=Decimal(200),
        protein=Decimal(20),
        fat=Decimal(10),
        carbs=Decimal(30),
    )
    db_session.add_all([*users, product])
    db_session.commit()
    owner, other = [
        {"Authorization": f"Bearer {create_access_token(u.id)}"} for u in users
    ]
    recipe = client.post(
        "/recipes",
        headers=owner,
        json={
            "name": "Lunch",
            "cooked_weight_grams": 200,
            "ingredients": [{"product_id": product.id, "grams": 100}],
        },
    )
    assert recipe.status_code == 201, recipe.text
    recipe_id = recipe.json()["id"]
    assert isinstance(recipe_id, int)
    return owner, other, product.id, recipe_id


def test_recipe_diary_history(
    client: TestClient, sources: RecipeSources, db_session: Session
) -> None:
    owner, other, product_id, recipe_id = sources
    body = {**BODY, "recipe_id": recipe_id}
    assert client.post("/food-entries", headers=other, json=body).status_code == 404
    response = client.post("/food-entries", headers=owner, json=body)
    assert response.status_code == 201, response.text
    entry = response.json()
    url = f"/food-entries/{entry['id']}"
    assert entry["recipe_id"] == recipe_id and entry["recipe_name"] == "Lunch"
    assert entry["product_id"] is None and entry["product_name"] is None
    assert {k: Decimal(entry[k]) for k in ("calories", "protein", "fat", "carbs")} == {
        "calories": 150,
        "protein": 15,
        "fat": Decimal("7.5"),
        "carbs": Decimal("22.5"),
    }
    product = db_session.get(Product, product_id)
    assert product is not None
    product.calories = Decimal(400)
    db_session.commit()
    assert (
        client.patch(
            f"/recipes/{recipe_id}",
            headers=owner,
            json={"name": "New lunch", "cooked_weight_grams": 100},
        ).status_code
        == 200
    )
    assert client.get(url, headers=owner).json() == entry
    fresh = client.post("/food-entries", headers=owner, json=body).json()
    assert fresh["recipe_name"] == "New lunch"
    assert Decimal(fresh["calories"]) == 600
    assert (
        client.delete(f"/food-entries/{fresh['id']}", headers=owner).status_code == 204
    )
    assert client.delete(f"/recipes/{recipe_id}", headers=owner).status_code == 204
    updated = client.patch(
        url, headers=owner, json={"grams": 200, "recipe_id": recipe_id}
    )
    assert updated.status_code == 200
    assert Decimal(updated.json()["calories"]) == 200
    assert updated.json()["recipe_name"] == "Lunch"
    assert client.get(url, headers=other).status_code == 404
    assert client.post("/food-entries", headers=owner, json=body).status_code == 404

    for scope, target in (
        ("entry", "2026-12-16"),
        ("meal", "2026-12-17"),
        ("day", "2026-12-18"),
    ):
        data: dict[str, str | int] = {
            "scope": scope,
            "target_day": target,
            "timezone_name": "UTC",
        }
        if scope == "entry":
            data["entry_id"] = entry["id"]
        else:
            data["source_day"] = "2026-12-15"
            if scope == "meal":
                data["meal_type"] = "lunch"
        result = client.post("/food-entries/copy", headers=owner, json=data)
        assert result.status_code == 201, result.text
        assert result.json()["copied_count"] == 1

    # Mixed product and recipe entries contribute through the same aggregates.
    assert (
        client.post(
            "/food-entries", headers=owner, json={**BODY, "product_id": product_id}
        ).status_code
        == 201
    )
    rows = client.get("/food-entries", headers=owner, params=PERIOD).json()
    assert len(rows) == 2
    assert (
        Decimal(
            client.get("/food-entries/summary", headers=owner, params=PERIOD).json()[
                "calories"
            ]
        )
        == 800
    )
    assert (
        Decimal(
            client.get(
                "/food-entries/summary/by-meal", headers=owner, params=PERIOD
            ).json()[0]["calories"]
        )
        == 800
    )
    analytics = client.get(
        "/nutrition-analytics",
        headers=owner,
        params={"start": "2026-12-15", "end": "2026-12-19", "timezone_name": "UTC"},
    )
    assert analytics.status_code == 200, analytics.text
    assert [Decimal(day["calories"]) for day in analytics.json()["days"]] == [
        800,
        200,
        200,
        200,
    ]
    assert (
        client.put(
            "/nutrition-goals",
            headers=owner,
            json={
                "calories": 1000,
                "protein": 100,
                "fat": 50,
                "carbs": 100,
            },
        ).status_code
        == 200
    )
    progress = client.get(
        "/nutrition-goals/progress",
        headers=owner,
        params={"day": "2026-12-15", "timezone_name": "UTC"},
    )
    assert progress.status_code == 200, progress.text
    assert Decimal(progress.json()["calories"]["consumed"]) == 800


def test_recipe_source_replacement_and_validation(
    client: TestClient, sources: RecipeSources
) -> None:
    owner, other, product_id, recipe_id = sources
    for fields in (
        {},
        {"recipe_id": None},
        {"recipe_id": "1"},
        {"product_id": product_id, "recipe_id": recipe_id},
        {"recipe_id": recipe_id, "product_id": None},
        {"recipe_id": recipe_id, "recipe_name": "forged"},
    ):
        assert (
            client.post("/food-entries", headers=owner, json=BODY | fields).status_code
            == 422
        )
    assert (
        client.post(
            "/food-entries", headers=owner, json=BODY | {"recipe_id": 2147483647}
        ).status_code
        == 404
    )
    entry = client.post(
        "/food-entries", headers=owner, json=BODY | {"product_id": product_id}
    ).json()
    url = f"/food-entries/{entry['id']}"
    assert (
        client.patch(url, headers=other, json={"recipe_id": recipe_id}).status_code
        == 404
    )
    assert client.patch(url, headers=owner, json={"recipe_id": None}).status_code == 422
    assert (
        client.patch(
            url, headers=owner, json={"recipe_id": recipe_id, "product_id": product_id}
        ).status_code
        == 422
    )
    result = client.patch(url, headers=owner, json={"recipe_id": recipe_id})
    assert result.status_code == 200
    assert (
        result.json()["product_id"] is None
        and Decimal(result.json()["calories"]) == 150
    )
    result = client.patch(url, headers=owner, json={"product_id": product_id})
    assert result.status_code == 200
    assert result.json()["recipe_id"] is None and result.json()["recipe_name"] is None
    assert Decimal(result.json()["calories"]) == 300

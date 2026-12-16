from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token


@pytest.fixture
def setup_recipe(db_session: Session):
    users = [User(username=f"cook_{i}", password_hash="unused") for i in range(2)]
    products = [
        Product(
            name=f"food_{i}",
            calories=Decimal(100 * i),
            protein=Decimal(10 * i),
            fat=Decimal(2 * i),
            carbs=Decimal(12 * i),
        )
        for i in (1, 2)
    ]
    db_session.add_all([*users, *products])
    db_session.commit()
    owner, other = [
        {"Authorization": f"Bearer {create_access_token(u.id)}"} for u in users
    ]
    return (
        owner,
        other,
        {
            "name": "  Lunch  ",
            "cooked_weight_grams": 300,
            "ingredients": [
                {"product_id": p.id, "grams": g}
                for p, g in zip(products, [100, 50], strict=True)
            ],
        },
    )


def test_recipe_lifecycle(client: TestClient, setup_recipe):
    owner, other, body = setup_recipe
    response = client.post("/recipes", headers=owner, json=body)
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Lunch"
    assert {k: Decimal(v) for k, v in data["total"].items()} == dict(
        calories=200, protein=20, fat=4, carbs=24
    )
    assert Decimal(data["per_100g"]["calories"]) == Decimal("66.67")
    url = f"/recipes/{data['id']}"
    assert Decimal(
        client.get(url + "?grams=200", headers=owner).json()["portion"]["calories"]
    ) == Decimal("133.33")
    assert client.get(url + "?grams=0", headers=owner).status_code == 422
    assert client.get("/recipes?limit=1", headers=owner).json() == [data]
    assert client.get("/recipes", headers=other).json() == []
    assert client.get(url, headers=other).status_code == 404
    assert client.patch(url, headers=other, json={"name": "x"}).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    updated = client.patch(
        url,
        headers=owner,
        json={"ingredients": body["ingredients"][:1], "cooked_weight_grams": 200},
    ).json()
    assert Decimal(updated["per_100g"]["calories"]) == 50
    assert len(updated["ingredients"]) == 1
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404


def test_recipe_rollback_and_product_deletion(client: TestClient, setup_recipe):
    owner, _, body = setup_recipe
    data = client.post("/recipes", headers=owner, json=body).json()
    url = f"/recipes/{data['id']}"
    missing = {
        "name": "invalid",
        "ingredients": [
            body["ingredients"][0],
            {"product_id": 2147483647, "grams": 20},
        ],
    }
    assert client.patch(url, headers=owner, json=missing).status_code == 404
    assert (
        client.post("/recipes", headers=owner, json=body | missing).status_code == 404
    )
    assert client.get("/recipes", headers=owner).json() == [data]
    admin = {
        "Authorization": "Bearer "
        + get_auth_settings().admin_api_key.get_secret_value()
    }
    product = f"/products/{body['ingredients'][0]['product_id']}"
    assert client.delete(product, headers=admin).status_code == 409
    assert client.delete(url, headers=owner).status_code == 204
    assert client.delete(product, headers=admin).status_code == 204


@pytest.mark.parametrize(
    "change",
    [
        {"name": " "},
        {"ingredients": []},
        {"ingredients": [{"product_id": 1, "grams": 0}]},
        {"cooked_weight_grams": 0},
        {"ingredients": [{"product_id": 1, "grams": 10}] * 2},
        {"user_id": 1},
        {"name": None},
    ],
)
def test_recipe_validation(client: TestClient, setup_recipe, change):
    owner, _, body = setup_recipe
    assert client.post("/recipes", headers=owner, json=body | change).status_code == 422
    assert client.patch("/recipes/1", headers=owner, json=change).status_code == 422


def test_recipe_auth(client: TestClient):
    assert client.get("/recipes").status_code == 401

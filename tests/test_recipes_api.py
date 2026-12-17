from decimal import Decimal
from typing import TypedDict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token


class IngredientPayload(TypedDict):
    product_id: int
    grams: int | str


class RecipePayload(TypedDict):
    name: str
    cooked_weight_grams: int
    ingredients: list[IngredientPayload]


type RecipeSetup = tuple[dict[str, str], dict[str, str], RecipePayload]


@pytest.fixture
def setup_recipe(db_session: Session) -> RecipeSetup:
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


def test_recipe_lifecycle(client: TestClient, setup_recipe: RecipeSetup) -> None:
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


def test_recipe_rollback_and_product_deletion(
    client: TestClient, setup_recipe: RecipeSetup
) -> None:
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
def test_recipe_validation(
    client: TestClient, setup_recipe: RecipeSetup, change: dict[str, object]
) -> None:
    owner, _, body = setup_recipe
    assert client.post("/recipes", headers=owner, json=body | change).status_code == 422
    assert client.patch("/recipes/1", headers=owner, json=change).status_code == 422


def test_recipe_auth(client: TestClient) -> None:
    assert client.get("/recipes").status_code == 401


def test_recipe_pagination_and_cache(
    client: TestClient, setup_recipe: RecipeSetup
) -> None:
    owner, other, body = setup_recipe
    pages = [
        client.post("/recipes", headers=owner, json=body | {"name": str(i)}).json()
        for i in range(3)
    ]
    for offset, expected in enumerate(reversed(pages)):
        response = client.get(f"/recipes?limit=1&offset={offset}", headers=owner)
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json() == [expected]
        assert len(expected["ingredients"]) == 2
    url = f"/recipes/{pages[0]['id']}"
    assert client.patch(url, headers=owner, json={}).status_code == 422
    denied = client.get(url, headers=other)
    assert denied.status_code == 404
    assert denied.headers["Cache-Control"] == "no-store"


def test_recipe_limit(
    client: TestClient, setup_recipe: RecipeSetup, db_session: Session
) -> None:
    owner, _, body = setup_recipe
    products = [
        Product(name=f"limit_{i}", calories=1, protein=0, fat=0, carbs=0)
        for i in range(101)
    ]
    db_session.add_all(products)
    db_session.commit()
    items = [{"product_id": p.id, "grams": 1} for p in products]
    assert (
        client.post(
            "/recipes", headers=owner, json=body | {"ingredients": items}
        ).status_code
        == 422
    )
    result = client.post(
        "/recipes", headers=owner, json=body | {"ingredients": items[:100]}
    )
    assert result.status_code == 201
    assert len(result.json()["ingredients"]) == 100


def test_recipe_round_once_and_recalculate(
    client: TestClient, setup_recipe: RecipeSetup
) -> None:
    owner, _, body = setup_recipe
    item = body["ingredients"][0] | {"grams": "0.50"}
    admin = {
        "Authorization": "Bearer "
        + get_auth_settings().admin_api_key.get_secret_value()
    }
    product = f"/products/{item['product_id']}"
    assert client.patch(product, headers=admin, json={"calories": 1}).status_code == 200
    response = client.post(
        "/recipes",
        headers=owner,
        json=body | {"ingredients": [item], "cooked_weight_grams": 1},
    )
    result = response.json()
    assert Decimal(result["total"]["calories"]) == Decimal("0.01")
    assert Decimal(result["per_100g"]["calories"]) == Decimal("0.50")
    assert client.patch(product, headers=admin, json={"calories": 2}).status_code == 200
    updated = client.get(f"/recipes/{result['id']}?grams=2.50", headers=owner).json()
    assert Decimal(updated["portion"]["calories"]) == Decimal("0.03")
    assert Decimal(updated["per_100g"]["calories"]) == 1


@pytest.mark.parametrize("operation", ["patch", "delete"])
def test_recipe_commit_rollback(
    operation: str,
    setup_recipe: RecipeSetup,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from macrotrack.schemas.recipe import RecipeCreate, RecipeUpdate
    from macrotrack.services.recipes import delete_recipe, get_recipe, save_recipe
    from macrotrack.tokens import decode_access_token

    owner, _, body = setup_recipe
    uid = decode_access_token(owner["Authorization"].split()[1])
    assert uid is not None
    recipe = save_recipe(db_session, uid, RecipeCreate.model_validate(body))

    def fail() -> None:
        raise RuntimeError("commit failed")

    with monkeypatch.context() as patch:
        patch.setattr(db_session, "commit", fail)
        with pytest.raises(RuntimeError, match="commit failed"):
            if operation == "delete":
                delete_recipe(db_session, uid, recipe.id)
            else:
                save_recipe(
                    db_session,
                    uid,
                    RecipeUpdate.model_validate(
                        {"ingredients": body["ingredients"][:1]}
                    ),
                    recipe.id,
                )
    assert not db_session.in_transaction()
    assert get_recipe(db_session, uid, recipe.id) == recipe

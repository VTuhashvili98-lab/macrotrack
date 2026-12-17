from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.food_entry import FoodEntryCreate
from macrotrack.services.food_entries import create_food_entry

DATA = {"name": "Milk", "calories": "60", "protein": "3", "fat": "3", "carbs": "5"}


@pytest.fixture
def admin() -> dict[str, str]:
    key = get_auth_settings().admin_api_key.get_secret_value()
    return {"Authorization": f"Bearer {key}"}


def test_crud(client: TestClient, admin: dict[str, str]) -> None:
    response = client.post(
        "/products", headers=admin, json={**DATA, "name": "  Whole   Milk  "}
    )
    assert response.status_code == 201
    product = response.json()
    assert product["name"] == "Whole Milk"
    url = f"/products/{product['id']}"
    assert client.get(url).json() == product
    response = client.patch(url, headers=admin, json={"brand": "Example"})
    assert response.status_code == 200
    assert response.json()["brand"] == "Example"
    assert Decimal(response.json()["calories"]) == 60
    response = client.patch(url, headers=admin, json={"brand": None})
    assert response.status_code == 200
    assert response.json()["brand"] is None
    assert client.delete(url, headers=admin).status_code == 204
    assert client.get(url).status_code == 404
    assert client.patch(url, headers=admin, json={"name": "New"}).status_code == 404
    assert client.delete(url, headers=admin).status_code == 404


def test_duplicate_without_brand(client: TestClient, admin: dict[str, str]) -> None:
    first = client.post("/products", headers=admin, json=DATA)
    assert first.status_code == 201
    duplicate = client.post(
        "/products", headers=admin, json={**DATA, "name": "  MILK  "}
    )
    assert duplicate.status_code == 409
    second = client.post("/products", headers=admin, json={**DATA, "name": "Tea"})
    assert second.status_code == 201
    url = f"/products/{second.json()['id']}"
    assert client.patch(url, headers=admin, json={"name": "milk"}).status_code == 409
    assert client.get(url).json()["name"] == "Tea"
    assert client.patch(url, headers=admin, json={"name": "TEA"}).status_code == 200


@pytest.mark.parametrize(
    "payload",
    [
        {"id": 1},
        {"name": "bad\x00name"},
        {"brand": "bad\x00brand"},
        {"unknown": "value"},
        {"name": "   "},
        {"name": None},
        {"name": "x" * 201},
        {"calories": -1},
        {"protein": None},
        {"fat": "NaN"},
        {"carbs": "0.001"},
        {"brand": "x" * 101},
    ],
)
def test_invalid_payload(
    client: TestClient, admin: dict[str, str], payload: dict[str, object]
) -> None:
    assert (
        client.post("/products", headers=admin, json={**DATA, **payload}).status_code
        == 422
    )
    created = client.post("/products", headers=admin, json=DATA)
    assert created.status_code == 201
    url = f"/products/{created.json()['id']}"
    assert client.patch(url, headers=admin, json=payload).status_code == 422
    assert client.get(url).json() == created.json()


def test_search_and_pagination(client: TestClient, admin: dict[str, str]) -> None:
    for name in ["zebra milk", "Apple milk", "Banana milk", "100% juice", "100x juice"]:
        assert (
            client.post(
                "/products", headers=admin, json={**DATA, "name": name}
            ).status_code
            == 201
        )
    response = client.get("/products", params={"search": "MILK", "limit": 2})
    assert response.status_code == 200
    assert [p["name"] for p in response.json()] == ["Apple milk", "Banana milk"]
    response = client.get(
        "/products", params={"search": "milk", "limit": 2, "offset": 2}
    )
    assert [p["name"] for p in response.json()] == ["zebra milk"]
    assert client.get("/products", params={"search": "milk", "offset": 3}).json() == []
    assert [
        p["name"] for p in client.get("/products", params={"search": "%"}).json()
    ] == ["100% juice"]


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"offset": 2147483648},
        {"search": ""},
        {"search": "bad\x00search"},
        {"search": "   "},
        {"search": "x" * 201},
    ],
)
def test_invalid_query(client: TestClient, params: dict[str, str | int]) -> None:
    assert client.get("/products", params=params).status_code == 422


def test_referenced_product(
    client: TestClient, admin: dict[str, str], db_session: Session
) -> None:
    response = client.post("/products", headers=admin, json=DATA)
    assert response.status_code == 201
    product_id = response.json()["id"]
    user = User(username="product_test_user", password_hash="unused")
    db_session.add(user)
    db_session.flush()
    create_food_entry(
        db_session,
        user.id,
        FoodEntryCreate(
            product_id=product_id,
            grams=Decimal("100"),
            eaten_at=datetime.now(timezone.utc),
        ),
    )
    db_session.commit()
    url = f"/products/{product_id}"
    response = client.delete(url, headers=admin)
    assert response.status_code == 409
    assert response.json() == {"detail": "Product is used in food entries"}
    assert client.get(url).status_code == 200


def test_default_page(client: TestClient, db_session: Session) -> None:
    db_session.add_all(
        [Product(**{**DATA, "name": f"Item {i:03}"}) for i in range(101)]
    )
    db_session.commit()
    response = client.get("/products")
    assert response.status_code == 200
    assert len(response.json()) == 100
    assert response.json()[0]["name"] == "Item 000"
    assert (
        client.get("/products", params={"offset": 100}).json()[0]["name"] == "Item 100"
    )


def test_patch_nutrients_and_whitespace(
    client: TestClient, admin: dict[str, str]
) -> None:
    response = client.post("/products", headers=admin, json=DATA)
    assert response.status_code == 201
    url = f"/products/{response.json()['id']}"
    values = {"calories": "999999.99", "protein": "0", "fat": "1.25", "carbs": "2.50"}
    response = client.patch(
        url, headers=admin, json={**values, "name": "  Whole\t\n Milk "}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Whole Milk"
    for field, value in values.items():
        assert Decimal(response.json()[field]) == Decimal(value)


@pytest.mark.parametrize(
    ("search", "expected"),
    [("МОЛОКО", "Молоко"), ("_", "a_b"), ("/", "a/b")],
)
def test_literal_search(
    client: TestClient, admin: dict[str, str], search: str, expected: str
) -> None:
    for name in ["Молоко", "a_b", "a/b", "axb"]:
        assert (
            client.post(
                "/products", headers=admin, json={**DATA, "name": name}
            ).status_code
            == 201
        )
    response = client.get("/products", params={"search": search})
    assert response.status_code == 200
    assert [p["name"] for p in response.json()] == [expected]


def test_patch_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"][
        "ProductUpdate"
    ]
    assert not schema.get("required")
    for field in ("name", "calories", "protein", "fat", "carbs"):
        prop = schema["properties"][field]
        assert prop.get("type") != "null"
        assert all(item.get("type") != "null" for item in prop.get("anyOf", []))
        assert "default" not in prop


@pytest.mark.parametrize("field", ["calories", "protein", "fat", "carbs"])
def test_nutrient_distinguishes_products(
    client: TestClient, admin: dict[str, str], field: str
) -> None:
    data = {**DATA, "brand": "Dairy"}
    first = client.post("/products", headers=admin, json=data)
    assert first.status_code == 201
    variant = client.post("/products", headers=admin, json={**data, field: "3.01"})
    assert variant.status_code == 201
    assert variant.json()["id"] != first.json()["id"]
    url = f"/products/{variant.json()['id']}"
    conflict = client.patch(url, headers=admin, json={field: DATA[field]})
    assert conflict.status_code == 409
    assert client.get(url).json() == variant.json()


def test_shared_name_and_brand_search(
    client: TestClient, admin: dict[str, str]
) -> None:
    data = {**DATA, "name": "Молоко 3,2%"}
    brands = ["Простоквашино", "Домик в деревне"]
    ids: list[int] = []
    for brand in brands:
        response = client.post(
            "/products", headers=admin, json={**data, "brand": brand}
        )
        assert response.status_code == 201
        ids.append(response.json()["id"])

    for offset, product_id in enumerate(ids):
        page = client.get(
            "/products", params={"search": "молоко", "offset": offset, "limit": 1}
        )
        assert [p["id"] for p in page.json()] == [product_id]
    result = client.get("/products", params={"search": " В   ДЕРЕВ "})
    assert [p["id"] for p in result.json()] == [ids[1]]
    duplicate = client.post(
        "/products",
        headers=admin,
        json={
            **data,
            "name": " МОЛОКО  3,2%",
            "brand": " домик\tв  ДЕРЕВНЕ ",
            "protein": "3.00",
        },
    )
    assert duplicate.status_code == 409
    url = f"/products/{ids[0]}"
    assert (
        client.patch(url, headers=admin, json={"brand": "домик в деревне"}).status_code
        == 409
    )
    assert client.get(url).json()["brand"] == brands[0]
    updated = client.patch(
        url, headers=admin, json={"brand": " Домик   в деревне ", "fat": "3.2"}
    )
    assert updated.status_code == 200
    assert updated.json()["brand"] == brands[1]


def test_blank_brand_is_missing(client: TestClient, admin: dict[str, str]) -> None:
    created = client.post("/products", headers=admin, json={**DATA, "brand": "\t  "})
    assert created.status_code == 201
    assert created.json()["brand"] is None
    assert client.post("/products", headers=admin, json=DATA).status_code == 409
    variant = client.post("/products", headers=admin, json={**DATA, "brand": "Dairy"})
    assert variant.status_code == 201
    url = f"/products/{variant.json()['id']}"
    assert client.patch(url, headers=admin, json={"brand": None}).status_code == 409
    assert client.get(url).json() == variant.json()


def test_literal_brand_search(client: TestClient, admin: dict[str, str]) -> None:
    for brand in ("A%_/B", "Axx/B", "A%x/B"):
        response = client.post(
            "/products", headers=admin, json={**DATA, "brand": brand}
        )
        assert response.status_code == 201
    for query in ("%", "_", "%_/"):
        result = client.get("/products", params={"search": query})
        expected = ["A%_/B", "A%x/B"] if query == "%" else ["A%_/B"]
        assert [p["brand"] for p in result.json()] == expected

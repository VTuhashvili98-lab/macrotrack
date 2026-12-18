from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from macrotrack.models.favorite_product import FavoriteProduct
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.tokens import create_access_token


@pytest.fixture
def favorites(db_session: Session) -> tuple[list[int], list[int]]:
    users = [User(username=f"fav_{i}", password_hash="unused") for i in range(2)]
    products = [
        Product(
            name=name,
            calories=Decimal("100"),
            protein=Decimal("5"),
            fat=Decimal("1"),
            carbs=Decimal("10"),
        )
        for name in ("Z milk", "apple Milk", "100% juice", "100x juice")
    ]
    db_session.add_all([*users, *products])
    db_session.commit()
    return [user.id for user in users], [product.id for product in products]


def auth(user_id: int) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.mark.parametrize(
    ("method", "url"),
    [("GET", "/favorites"), ("PUT", "/favorites/1"), ("DELETE", "/favorites/1")],
)
def test_favorites_require_auth(client: TestClient, method: str, url: str) -> None:
    assert client.request(method, url).status_code == 401


def test_favorite_lifecycle(
    client: TestClient, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    owner, other = map(auth, users)
    url = f"/favorites/{products[0]}"
    assert client.get("/favorites", headers=owner).json() == []
    for _ in range(2):
        response = client.put(url, headers=owner)
        assert response.status_code == 204
        assert response.content == b""
        assert response.headers["Cache-Control"] == "no-store"
    assert client.get("/favorites", headers=other).json() == []
    assert client.delete(url, headers=other).status_code == 204
    product = client.get(f"/products/{products[0]}").json()
    response = client.get("/favorites", headers=owner)
    assert response.json() == [product]
    assert response.headers["Cache-Control"] == "no-store"
    assert client.put(url, headers=other).status_code == 204
    for _ in range(2):
        response = client.delete(url, headers=owner)
        assert response.status_code == 204
        assert response.content == b""
    assert client.get("/favorites", headers=owner).json() == []
    assert client.get("/favorites", headers=other).json() == [product]
    assert client.get(f"/products/{products[0]}").json() == product


def test_favorite_search_and_pagination(
    client: TestClient, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    headers = auth(users[0])
    for product_id in products:
        response = client.put(f"/favorites/{product_id}", headers=headers)
        assert response.status_code == 204
    params: dict[str, str | int] = {"search": " MILK ", "limit": 1, "offset": 1}
    page = client.get("/favorites", headers=headers, params=params)
    assert [p["name"] for p in page.json()] == ["Z milk"]
    literal = client.get("/favorites", headers=headers, params={"search": "%"})
    assert [p["name"] for p in literal.json()] == ["100% juice"]


def test_invalid_favorites(
    client: TestClient, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    headers = auth(users[0])
    for params in ({"limit": 101}, {"offset": -1}, {"search": " "}):
        response = client.get("/favorites", headers=headers, params=params)
        assert response.status_code == 422
    for invalid in ("0", "-1", "2147483648", "abc"):
        assert client.put(f"/favorites/{invalid}", headers=headers).status_code == 422
        response = client.delete(f"/favorites/{invalid}", headers=headers)
        assert response.status_code == 422
    missing = client.put("/favorites/2147483647", headers=headers)
    assert missing.status_code == 404
    assert missing.headers["Cache-Control"] == "no-store"
    assert client.put(f"/favorites/{products[0]}", headers=headers).status_code == 204


def test_favorite_cascades(
    client: TestClient, db_session: Session, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    url = f"/favorites/{products[0]}"
    for user_id in users:
        assert client.put(url, headers=auth(user_id)).status_code == 204
    count = (
        select(func.count())
        .select_from(FavoriteProduct)
        .where(FavoriteProduct.product_id == products[0])
    )
    assert db_session.scalar(count) == 2
    db_session.execute(delete(User).where(User.id == users[0]))
    assert db_session.scalar(count) == 1
    db_session.execute(delete(Product).where(Product.id == products[0]))
    assert db_session.scalar(count) == 0


def test_favorite_brand_search_is_personal(
    client: TestClient, db_session: Session, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    for index, user_id in enumerate(users):
        product = db_session.get(Product, products[index])
        assert product is not None
        product.brand = "Example Dairy"
        db_session.commit()
        assert (
            client.put(f"/favorites/{product.id}", headers=auth(user_id)).status_code
            == 204
        )
    result = client.get(
        "/favorites", headers=auth(users[0]), params={"search": "dAiRy"}
    )
    assert result.status_code == 200
    assert [p["id"] for p in result.json()] == [products[0]]


def test_favorite_word_search(
    client: TestClient, db_session: Session, favorites: tuple[list[int], list[int]]
) -> None:
    users, products = favorites
    for pid, name in zip(
        products,
        ["Пористый шоколад", "Рисовые хлопья", "Рис варёный", "Рис"],
        strict=True,
    ):
        item = db_session.get(Product, pid)
        assert item is not None
        item.name = name
    db_session.commit()
    for i, pid in enumerate(products):
        assert (
            client.put(
                f"/favorites/{pid}", headers=auth(users[int(i == 3)])
            ).status_code
            == 204
        )
    data = client.get(
        "/favorites", headers=auth(users[0]), params={"search": "рис"}
    ).json()
    assert [p["name"] for p in data] == ["Рис варёный", "Рисовые хлопья"]

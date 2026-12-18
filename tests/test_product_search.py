from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from macrotrack.catalog.importer import import_products
from macrotrack.catalog.usda import audit
from macrotrack.models.product import Product
from macrotrack.services.products import list_products


@pytest.fixture
def catalog(db_session: Session) -> None:
    db_session.add_all(
        Product(
            name=name,
            brand=brand,
            calories=Decimal("100"),
            protein=Decimal("4"),
            fat=Decimal("4"),
            carbs=Decimal("12"),
        )
        for name, brand in (
            ("Пористый шоколад", "Фабрика"),
            ("Пшено шлифованное", "ООО Кристалл"),
            ("Гречка в томатном соусе", "Милти"),
            ("Рис басмати", "Увелка"),
            ("Рисовые хлопья", "Бренд"),
            ("Рисово-кукурузные хлебцы", None),
            ("Смесь с рисом", "Maxler"),
            ("Протеин", "Maxler"),
            ("Молоко 3,2%", "Домик в деревне"),
        )
    )
    db_session.flush()
    import_products(
        db_session.connection(), audit().candidates, source="usda_sr_legacy", apply=True
    )
    db_session.commit()


@pytest.mark.usefixtures("catalog")
def test_rice_results_are_ranked_before_pagination(client: TestClient) -> None:
    def names(offset: int, limit: int) -> list[str]:
        response = client.get(
            "/products", params={"search": "  РИС  ", "offset": offset, "limit": limit}
        )
        assert response.status_code == 200
        return [item["name"] for item in response.json()]

    results = names(0, 100)
    assert results[:2] == [
        "Рис белый длиннозёрный варёный",
        "Рис белый длиннозёрный сухой",
    ]
    assert "Пористый шоколад" not in results
    assert "Пшено шлифованное" not in results
    assert results.index("Рис басмати") < results.index("Рисовые хлопья")
    assert "Рисово-кукурузные хлебцы" in results
    assert len(results) == len(set(results))
    assert names(0, 2) + names(2, 3) == results[:5]


@pytest.mark.usefixtures("catalog")
@pytest.mark.parametrize(
    ("query", "first"),
    [
        ("ГРЕЧКА", "Гречка варёная"),
        ("гречку", "Гречка варёная"),
        ("гречка вареная", "Гречка варёная"),
        ("рис вареный", "Рис белый длиннозёрный варёный"),
        ("варёный рис", "Рис белый длиннозёрный варёный"),
        ("рис сух", "Рис белый длиннозёрный сухой"),
        ("РиС  длиннозер", "Рис белый длиннозёрный варёный"),
        ("томатный соус", "Томатный соус"),
        ("рис УВЕЛ", "Рис басмати"),
        ("молоко 3,2%", "Молоко 3,2%"),
        ("молоко дерев", "Молоко 3,2%"),
        ("отварная гречка", "Гречка варёная"),
    ],
)
def test_real_queries(db_session: Session, query: str, first: str) -> None:
    assert list_products(db_session, search=query, limit=1)[0].name == first


@pytest.mark.usefixtures("catalog")
def test_ingredient_and_brand_queries(db_session: Session) -> None:
    for query in ["картошка", "курица", "молоко", "яйца"]:
        page = list_products(db_session, search=query, limit=2)
        assert len(page) == 2 and all(p.brand is None for p in page)
    assert [p.name for p in list_products(db_session, search="maxler")] == [
        "Протеин",
        "Смесь с рисом",
    ]
    assert "Рисовые хлопья" in {
        p.name for p in list_products(db_session, search="рисовый")
    }
    assert (
        list_products(db_session, search="гречка томат")[0].name
        == "Гречка в томатном соусе"
    )


@pytest.mark.usefixtures("catalog")
@pytest.mark.parametrize(
    "query", ["*", ".*", "(", "[", "!", "рис | молоко", "рис:*", "рис' &", "Ы" * 200]
)
def test_query_is_data_not_search_syntax(db_session: Session, query: str) -> None:
    assert list_products(db_session, search=query) == []

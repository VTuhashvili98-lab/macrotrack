from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from macrotrack.schemas.food_entry import (
    FoodEntryCreate,
    FoodEntryRead,
    FoodEntryUpdate,
)

EATEN_AT = "2026-12-14T09:00:00+03:00"


def test_create_food_entry() -> None:
    entry = FoodEntryCreate.model_validate(
        {"product_id": 1, "grams": "250.50", "eaten_at": EATEN_AT}
    )

    assert entry.product_id == 1
    assert entry.grams == Decimal("250.50")
    assert entry.eaten_at.utcoffset() is not None


@pytest.mark.parametrize("grams", ["0", "-1", "0.001", "1000000", "NaN", "Infinity"])
def test_create_rejects_invalid_grams(grams: str) -> None:
    with pytest.raises(ValidationError):
        FoodEntryCreate.model_validate(
            {"product_id": 1, "grams": grams, "eaten_at": EATEN_AT}
        )


@pytest.mark.parametrize("product_id", [0, -1, 2_147_483_648])
def test_create_rejects_invalid_product_id(product_id: int) -> None:
    with pytest.raises(ValidationError):
        FoodEntryCreate.model_validate(
            {"product_id": product_id, "grams": "250", "eaten_at": EATEN_AT}
        )


def test_create_requires_timezone() -> None:
    with pytest.raises(ValidationError):
        FoodEntryCreate.model_validate(
            {
                "product_id": 1,
                "grams": "250",
                "eaten_at": "2026-12-14T09:00:00",
            }
        )


@pytest.mark.parametrize("field_name", ["user_id", "id", "created_at", "calories"])
def test_create_rejects_server_managed_fields(field_name: str) -> None:
    with pytest.raises(ValidationError):
        FoodEntryCreate.model_validate(
            {
                "product_id": 1,
                "grams": "250",
                "eaten_at": EATEN_AT,
                field_name: 42,
            }
        )


def test_update_only_includes_provided_fields() -> None:
    entry = FoodEntryUpdate.model_validate({"grams": "125.50"})

    assert entry.model_dump(exclude_unset=True) == {"grams": Decimal("125.50")}


@pytest.mark.parametrize("field_name", ["product_id", "grams", "eaten_at"])
def test_update_rejects_explicit_null(field_name: str) -> None:
    with pytest.raises(ValidationError):
        FoodEntryUpdate.model_validate({field_name: None})


@pytest.mark.parametrize(
    "data",
    [
        {"grams": "0"},
        {"grams": "0.001"},
        {"product_id": 0},
        {"eaten_at": "2026-12-14T09:00:00"},
        {"user_id": 42},
        {"calories": 275},
    ],
)
def test_update_rejects_invalid_fields(data: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        FoodEntryUpdate.model_validate(data)


def test_read_includes_calculated_nutrients() -> None:
    timestamp = datetime(2026, 12, 14, 6, tzinfo=timezone.utc)
    result = SimpleNamespace(
        id=1,
        product_id=15,
        product_name="Buckwheat",
        grams=Decimal("250"),
        eaten_at=timestamp,
        created_at=timestamp,
        calories=Decimal("275"),
        protein=Decimal("10"),
        fat=Decimal("2.5"),
        carbs=Decimal("52.5"),
    )

    entry = FoodEntryRead.model_validate(result)

    assert entry.product_name == "Buckwheat"
    assert entry.calories == Decimal("275")
    assert entry.fat == Decimal("2.5")


@pytest.mark.parametrize("source", ["product_id", "recipe_id"])
@pytest.mark.parametrize("invalid_id", [True, False, "1", 1.0, 0, -1])
def test_source_id_error_location(source: str, invalid_id: object) -> None:
    with pytest.raises(ValidationError) as create_error:
        FoodEntryCreate.model_validate(
            {source: invalid_id, "grams": "100", "eaten_at": EATEN_AT}
        )
    assert create_error.value.errors()[0]["loc"] == (source,)
    with pytest.raises(ValidationError) as update_error:
        FoodEntryUpdate.model_validate({source: invalid_id})
    assert update_error.value.errors()[0]["loc"] == (source,)

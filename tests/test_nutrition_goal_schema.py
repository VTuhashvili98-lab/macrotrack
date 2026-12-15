from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from macrotrack.schemas.nutrition_goal import NutritionGoalRead, NutritionGoalWrite

FIELDS = ("calories", "protein", "fat", "carbs")


def _valid_goal() -> dict[str, object]:
    return {
        "calories": "2500.50",
        "protein": "130.25",
        "fat": "75.50",
        "carbs": "325.00",
    }


def test_write_accepts_decimal_targets() -> None:
    goal = NutritionGoalWrite.model_validate(_valid_goal())

    assert goal.model_dump() == {
        "calories": Decimal("2500.50"),
        "protein": Decimal("130.25"),
        "fat": Decimal("75.50"),
        "carbs": Decimal("325.00"),
    }


def test_write_accepts_numeric_json_values() -> None:
    goal = NutritionGoalWrite.model_validate_json(
        '{"calories": 2500, "protein": 130.25, "fat": 75, "carbs": 325}'
    )

    assert goal.protein == Decimal("130.25")


def test_write_accepts_zero_macronutrient_targets() -> None:
    goal = NutritionGoalWrite.model_validate(
        {"calories": "1", "protein": "0", "fat": "0", "carbs": "0"}
    )

    assert goal.protein == goal.fat == goal.carbs == Decimal("0")


def test_write_accepts_numeric_upper_boundary() -> None:
    goal = NutritionGoalWrite.model_validate(
        dict.fromkeys(FIELDS, "999999.99")
    )

    assert all(value == Decimal("999999.99") for value in goal.model_dump().values())


def test_write_rejects_zero_calories() -> None:
    with pytest.raises(ValidationError):
        NutritionGoalWrite.model_validate({**_valid_goal(), "calories": "0"})


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize(
    "value", ["-1", "0.001", "1000000", "NaN", "Infinity", "-Infinity", None, True]
)
def test_write_rejects_invalid_targets(field: str, value: object) -> None:
    with pytest.raises(ValidationError):
        NutritionGoalWrite.model_validate({**_valid_goal(), field: value})


@pytest.mark.parametrize("field", FIELDS)
def test_write_requires_all_targets(field: str) -> None:
    data = _valid_goal()
    del data[field]

    with pytest.raises(ValidationError):
        NutritionGoalWrite.model_validate(data)


@pytest.mark.parametrize("field", ["id", "user_id", "created_at", "updated_at"])
def test_write_rejects_server_managed_fields(field: str) -> None:
    with pytest.raises(ValidationError):
        NutritionGoalWrite.model_validate({**_valid_goal(), field: 42})


def test_read_from_attributes() -> None:
    created_at = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
    updated_at = datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
    source = SimpleNamespace(
        user_id=42,
        **_valid_goal(),
        created_at=created_at,
        updated_at=updated_at,
    )

    goal = NutritionGoalRead.model_validate(source)

    assert goal.calories == Decimal("2500.50")
    assert goal.created_at == created_at
    assert goal.updated_at == updated_at
    assert "user_id" not in goal.model_dump()


@pytest.mark.parametrize("field", ["created_at", "updated_at"])
def test_read_requires_aware_timestamps(field: str) -> None:
    data = {
        **_valid_goal(),
        "created_at": "2026-12-14T09:00:00+00:00",
        "updated_at": "2026-12-15T09:00:00+00:00",
        field: "2026-12-15T09:00:00",
    }

    with pytest.raises(ValidationError):
        NutritionGoalRead.model_validate(data)

from decimal import Decimal

import pytest
from pydantic import ValidationError

from macrotrack.schemas.nutrition_progress import (
    NutrientProgress,
    NutritionProgressRead,
)


def test_nutrient_progress_accepts_decimal_values() -> None:
    progress = NutrientProgress(
        target=Decimal("160"),
        consumed=Decimal("130.25"),
        remaining=Decimal("29.75"),
        percentage=Decimal("81.40625"),
    )
    assert progress.model_dump(mode="json") == {
        "target": "160",
        "consumed": "130.25",
        "remaining": "29.75",
        "percentage": "81.40625",
    }


def test_nutrient_progress_accepts_exceeded_target() -> None:
    progress = NutrientProgress(
        target=Decimal("100"),
        consumed=Decimal("120"),
        remaining=Decimal("-20"),
        percentage=Decimal("120"),
    )
    assert progress.remaining == Decimal("-20")
    assert progress.percentage == Decimal("120")


def test_nutrient_progress_accepts_undefined_percentage() -> None:
    progress = NutrientProgress(
        target=Decimal("0"),
        consumed=Decimal("5"),
        remaining=Decimal("-5"),
        percentage=None,
    )
    assert progress.model_dump(mode="json")["percentage"] is None


@pytest.mark.parametrize("field", ["target", "consumed", "percentage"])
def test_nutrient_progress_rejects_negative_values(field: str) -> None:
    data = {
        "target": "100",
        "consumed": "50",
        "remaining": "50",
        "percentage": "50",
        field: "-1",
    }
    with pytest.raises(ValidationError):
        NutrientProgress.model_validate(data)


def _progress_data() -> dict[str, object]:
    nutrient = {
        "target": "100",
        "consumed": "50",
        "remaining": "50",
        "percentage": "50",
    }
    return {
        "start": "2026-12-15T00:00:00+03:00",
        "end": "2026-12-16T00:00:00+03:00",
        "goal_days": 1,
        "period_days": 1,
        **dict.fromkeys(("calories", "protein", "fat", "carbs"), nutrient),
    }


def test_nutrition_progress_contains_all_nutrients_and_period() -> None:
    progress = NutritionProgressRead.model_validate(_progress_data())
    assert progress.calories == progress.protein == progress.fat == progress.carbs
    assert progress.start.utcoffset() is not None
    assert progress.end.utcoffset() is not None
    assert progress.start < progress.end


@pytest.mark.parametrize("field", ["start", "end"])
def test_nutrition_progress_requires_aware_boundaries(field: str) -> None:
    with pytest.raises(ValidationError):
        NutritionProgressRead.model_validate(
            {**_progress_data(), field: "2026-12-15T00:00:00"}
        )


@pytest.mark.parametrize("field", ["calories", "protein", "fat", "carbs"])
def test_nutrition_progress_requires_all_nutrients(field: str) -> None:
    data = _progress_data()
    del data[field]
    with pytest.raises(ValidationError):
        NutritionProgressRead.model_validate(data)

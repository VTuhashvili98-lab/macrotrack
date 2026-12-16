from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.schemas.food_entry import FoodEntryCreate
from macrotrack.schemas.nutrition_goal import NutritionGoalWrite
from macrotrack.services.food_entries import InvalidPeriodError, create_food_entry
from macrotrack.services.nutrition_goals import upsert_nutrition_goal
from macrotrack.services.nutrition_progress import (
    _calculate_nutrient_progress,
    get_nutrition_progress,
)

DAY = date(2026, 12, 15)
ZONE = "Europe/Moscow"


@pytest.fixture(autouse=True)
def known_goal_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fixed calendar dates in these tests must have a goal already in effect.
    monkeypatch.setattr(
        "macrotrack.services.nutrition_goals._now",
        lambda: datetime(2000, 1, 1, tzinfo=timezone.utc),
    )


@pytest.fixture
def progress_data(db_session: Session) -> tuple[int, int, int]:
    owner = User(username="progress_owner", password_hash="unused")
    other = User(username="progress_other", password_hash="unused")
    product = Product(
        name="Progress test product",
        calories=Decimal("200"),
        protein=Decimal("10"),
        fat=Decimal("5"),
        carbs=Decimal("30"),
    )
    db_session.add_all([owner, other, product])
    db_session.flush()
    ids = owner.id, other.id, product.id
    db_session.commit()
    return ids


def _set_goal(session: Session, user_id: int, calories: str = "400") -> None:
    upsert_nutrition_goal(
        session,
        user_id,
        NutritionGoalWrite.model_validate(
            {"calories": calories, "protein": "20", "fat": "0", "carbs": "30"}
        ),
    )


@pytest.mark.parametrize(
    ("target", "consumed", "remaining", "percentage"),
    [
        ("100", "0", "100", "0"),
        ("100", "75", "25", "75"),
        ("100", "100", "0", "100"),
        ("100", "125", "-25", "125"),
        ("0", "0", "0", None),
        ("0", "5", "-5", None),
        ("160", "130.25", "29.75", "81.40625"),
    ],
)
def test_calculate_nutrient_progress(
    target: str, consumed: str, remaining: str, percentage: str | None
) -> None:
    result = _calculate_nutrient_progress(Decimal(target), Decimal(consumed))
    assert result.target == Decimal(target)
    assert result.consumed == Decimal(consumed)
    assert result.remaining == Decimal(remaining)
    assert result.percentage == (
        Decimal(percentage) if percentage is not None else None
    )


def test_missing_goal(db_session: Session, progress_data: tuple[int, int, int]) -> None:
    assert get_nutrition_progress(db_session, progress_data[0], DAY, ZONE) is None


def test_empty_day(db_session: Session, progress_data: tuple[int, int, int]) -> None:
    owner, _, _ = progress_data
    _set_goal(db_session, owner)
    result = get_nutrition_progress(db_session, owner, DAY, ZONE)
    assert result is not None
    assert result.calories.consumed == 0
    assert result.calories.remaining == 400
    assert result.fat.percentage is None


def test_progress_uses_owned_entries_and_current_goal(
    db_session: Session, progress_data: tuple[int, int, int]
) -> None:
    owner, other, product_id = progress_data
    _set_goal(db_session, owner)
    start = datetime(2026, 12, 14, 21, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    for user_id, eaten_at in [
        (owner, start),
        (owner, end - timedelta(seconds=1)),
        (owner, start - timedelta(seconds=1)),
        (owner, end),
        (other, start),
    ]:
        create_food_entry(
            db_session,
            user_id,
            FoodEntryCreate(
                product_id=product_id,
                grams=Decimal("100"),
                eaten_at=eaten_at,
            ),
        )
    product = db_session.get(Product, product_id)
    assert product is not None
    product.calories = Decimal("999")
    db_session.commit()

    result = get_nutrition_progress(db_session, owner, DAY, ZONE)
    assert result is not None
    assert result.start == start
    assert result.end == end
    assert result.calories.consumed == 400
    assert result.calories.percentage == 100
    assert result.protein.consumed == 20
    assert result.fat.consumed == 10
    assert result.fat.percentage is None
    assert result.carbs.remaining == -30
    assert result.carbs.percentage == 200

    _set_goal(db_session, owner, "800")
    updated = get_nutrition_progress(db_session, owner, DAY, ZONE)
    assert updated is not None
    assert updated.calories.percentage == 50


@pytest.mark.parametrize(
    ("day", "hours"),
    [(date(2026, 3, 8), 23), (date(2026, 11, 1), 25)],
)
def test_daylight_saving_boundaries(
    db_session: Session, progress_data: tuple[int, int, int], day: date, hours: int
) -> None:
    owner, _, _ = progress_data
    _set_goal(db_session, owner)
    result = get_nutrition_progress(db_session, owner, day, "America/New_York")
    assert result is not None
    assert result.end.astimezone(timezone.utc) - result.start.astimezone(
        timezone.utc
    ) == timedelta(hours=hours)


@pytest.mark.parametrize(
    ("day", "zone"),
    [(DAY, "Invalid/Zone"), (date.max, ZONE), (date(2011, 12, 30), "Pacific/Apia")],
)
def test_invalid_day_or_timezone(
    db_session: Session, progress_data: tuple[int, int, int], day: date, zone: str
) -> None:
    with pytest.raises(InvalidPeriodError):
        get_nutrition_progress(db_session, progress_data[0], day, zone)

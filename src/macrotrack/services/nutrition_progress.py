from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from macrotrack.schemas.nutrition_progress import (
    NutrientProgress,
    NutritionProgressRead,
)
from macrotrack.services.food_entries import InvalidPeriodError, summarize_food_entries
from macrotrack.services.nutrition_goals import get_nutrition_goal


def _calculate_nutrient_progress(
    target: Decimal, consumed: Decimal
) -> NutrientProgress:
    return NutrientProgress(
        target=target,
        consumed=consumed,
        remaining=target - consumed,
        percentage=consumed / target * 100 if target else None,
    )


def get_nutrition_progress(
    session: Session, user_id: int, day: date, timezone_name: str
) -> NutritionProgressRead | None:
    try:
        zone = ZoneInfo(timezone_name)
        start = datetime.combine(day, time.min, tzinfo=zone)
        end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone)
        if start.astimezone(timezone.utc) >= end.astimezone(timezone.utc):
            raise InvalidPeriodError("Calendar day has no duration")
    except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
        if isinstance(exc, InvalidPeriodError):
            raise
        raise InvalidPeriodError("Invalid calendar day or timezone") from exc

    goal = get_nutrition_goal(session, user_id)
    if goal is None:
        return None

    consumed = summarize_food_entries(session, user_id, start, end)
    return NutritionProgressRead(
        start=start,
        end=end,
        calories=_calculate_nutrient_progress(goal.calories, consumed.calories),
        protein=_calculate_nutrient_progress(goal.protein, consumed.protein),
        fat=_calculate_nutrient_progress(goal.fat, consumed.fat),
        carbs=_calculate_nutrient_progress(goal.carbs, consumed.carbs),
    )

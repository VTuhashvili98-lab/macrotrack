from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from macrotrack.schemas.nutrition_progress import (
    NutrientProgress,
    NutritionProgressRead,
)
from macrotrack.services.food_entries import InvalidPeriodError, summarize_food_entries
from macrotrack.services.nutrition_goals import get_nutrition_goal
from macrotrack.time_utils import InvalidCalendarDayError, calendar_day_bounds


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
        start, end = calendar_day_bounds(day, zone)
    except InvalidCalendarDayError as exc:
        raise InvalidPeriodError(str(exc)) from exc
    except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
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

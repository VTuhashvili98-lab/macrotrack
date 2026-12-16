from datetime import date
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select, true
from sqlalchemy.orm import Session

from macrotrack.models.nutrition_goal import NutritionGoal
from macrotrack.schemas.nutrition_progress import (
    NutrientProgress,
    NutritionProgressRead,
)
from macrotrack.services.food_entries import InvalidPeriodError, food_entry_totals
from macrotrack.time_utils import (
    InvalidCalendarDayError,
    ProgressPeriod,
    calendar_period_bounds,
)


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
    session: Session,
    user_id: int,
    day: date,
    timezone_name: str,
    period: ProgressPeriod = "day",
) -> NutritionProgressRead | None:
    try:
        zone = ZoneInfo(timezone_name)
        start, end, days = calendar_period_bounds(day, zone, period)
    except InvalidCalendarDayError as exc:
        raise InvalidPeriodError(str(exc)) from exc
    except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
        raise InvalidPeriodError("Invalid calendar day or timezone") from exc

    # Read the goal and the aggregate in one PostgreSQL statement/snapshot.
    totals = food_entry_totals(user_id, start, end)
    statement = (
        select(
            NutritionGoal,
            totals.c.calories,
            totals.c.protein,
            totals.c.fat,
            totals.c.carbs,
        )
        .join_from(NutritionGoal, totals, true())
        .where(NutritionGoal.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    row = session.execute(statement).one_or_none()
    if row is None:
        return None

    goal, calories, protein, fat, carbs = row
    return NutritionProgressRead(
        start=start,
        end=end,
        calories=_calculate_nutrient_progress(goal.calories * days, calories),
        protein=_calculate_nutrient_progress(goal.protein * days, protein),
        fat=_calculate_nutrient_progress(goal.fat * days, fat),
        carbs=_calculate_nutrient_progress(goal.carbs * days, carbs),
    )

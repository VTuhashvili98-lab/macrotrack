from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import DateTime, and_, column, func, or_, select, true, values
from sqlalchemy.orm import Session

from macrotrack.models.food_entry import FoodEntry
from macrotrack.schemas.nutrition_progress import (
    NutrientProgress,
    NutritionProgressRead,
)
from macrotrack.services.food_entries import (
    InvalidPeriodError,
    nutrition_totals_columns,
)
from macrotrack.services.nutrition_goals import goal_versions
from macrotrack.time_utils import (
    InvalidCalendarDayError,
    ProgressPeriod,
    calendar_day_bounds,
    calendar_period_bounds,
    to_utc,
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
        first = (
            day - timedelta(days=day.weekday())
            if period == "week"
            else day.replace(day=1)
            if period == "month"
            else day
        )
        bounds = [
            tuple(map(to_utc, calendar_day_bounds(first + timedelta(days=i), zone)))
            for i in range(days)
        ]
    except InvalidCalendarDayError as exc:
        raise InvalidPeriodError(str(exc)) from exc
    except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
        raise InvalidPeriodError("Invalid calendar day or timezone") from exc

    calendar = values(
        column("starts_at", DateTime(timezone=True)),
        column("ends_at", DateTime(timezone=True)),
        name="calendar_days",
    ).data(bounds)
    versions = goal_versions(user_id)
    # A day uses the version active immediately before its exclusive end.
    # A goal change exactly at midnight belongs to the following day.
    covered = (
        select(
            calendar.c.starts_at,
            calendar.c.ends_at,
            versions.c.calories,
            versions.c.protein,
            versions.c.fat,
            versions.c.carbs,
        )
        .select_from(calendar)
        .join(
            versions,
            and_(
                versions.c.valid_from < calendar.c.ends_at,
                or_(
                    versions.c.valid_until.is_(None),
                    versions.c.valid_until >= calendar.c.ends_at,
                ),
            ),
        )
        .cte("covered_days")
    )
    # Separate target aggregation avoids multiplying goals by the number of
    # diary entries. Only days with known goals contribute to progress.
    targets = select(
        func.count().label("goal_days"),
        func.sum(covered.c.calories).label("calories"),
        func.sum(covered.c.protein).label("protein"),
        func.sum(covered.c.fat).label("fat"),
        func.sum(covered.c.carbs).label("carbs"),
    ).subquery()
    consumed = (
        select(*nutrition_totals_columns())
        .select_from(covered)
        .join(
            FoodEntry,
            and_(
                FoodEntry.user_id == user_id,
                FoodEntry.eaten_at >= covered.c.starts_at,
                FoodEntry.eaten_at < covered.c.ends_at,
            ),
        )
        .subquery()
    )
    # A single statement ensures goal history and diary totals agree.
    row = session.execute(
        select(
            targets.c.goal_days,
            targets.c.calories,
            targets.c.protein,
            targets.c.fat,
            targets.c.carbs,
            consumed.c.calories,
            consumed.c.protein,
            consumed.c.fat,
            consumed.c.carbs,
        )
        .select_from(targets)
        .join(consumed, true())
    ).one()
    goal_days, target_c, target_p, target_f, target_h, c, p, f, h = row
    if not goal_days:
        return None
    return NutritionProgressRead(
        start=start,
        end=end,
        goal_days=goal_days,
        period_days=days,
        calories=_calculate_nutrient_progress(target_c, c),
        protein=_calculate_nutrient_progress(target_p, p),
        fat=_calculate_nutrient_progress(target_f, f),
        carbs=_calculate_nutrient_progress(target_h, h),
    )

from datetime import date, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Date, DateTime, and_, column, select, values
from sqlalchemy.orm import Session

from macrotrack.models.food_entry import FoodEntry
from macrotrack.models.product import Product
from macrotrack.schemas.food_entry import FoodEntrySummary
from macrotrack.schemas.nutrition_analytics import DailyNutrition, NutritionAnalytics
from macrotrack.services.food_entries import (
    InvalidPeriodError,
    nutrition_totals_columns,
)
from macrotrack.time_utils import calendar_day_bounds, to_utc

MAX_ANALYTICS_DAYS = 366


def get_nutrition_analytics(
    session: Session, user_id: int, start: date, end: date, timezone_name: str
) -> NutritionAnalytics:
    count = (end - start).days
    if not 1 <= count <= MAX_ANALYTICS_DAYS:
        raise InvalidPeriodError("Select between 1 and 366 calendar days")

    # Use the same local boundaries as progress, including 23- and 25-hour days.
    bounds = []
    try:
        zone = ZoneInfo(timezone_name)
        for offset in range(count):
            day = start + timedelta(days=offset)
            lower, upper = calendar_day_bounds(day, zone)
            bounds.append((day, to_utc(lower), to_utc(upper)))
    except (ZoneInfoNotFoundError, OverflowError, ValueError) as exc:
        raise InvalidPeriodError("Invalid calendar day or timezone") from exc

    calendar = values(
        column("day", Date),
        column("starts_at", DateTime(timezone=True)),
        column("ends_at", DateTime(timezone=True)),
        name="calendar_days",
    ).data(bounds)
    # Keep the owner filter in the join so days with no entries survive.
    statement = (
        select(calendar.c.day, *nutrition_totals_columns())
        .select_from(calendar)
        .outerjoin(
            FoodEntry,
            and_(
                FoodEntry.user_id == user_id,
                FoodEntry.eaten_at >= calendar.c.starts_at,
                FoodEntry.eaten_at < calendar.c.ends_at,
            ),
        )
        .outerjoin(Product, Product.id == FoodEntry.product_id)
        .group_by(calendar.c.day)
        .order_by(calendar.c.day)
    )
    rows = session.execute(statement).mappings()
    days = [DailyNutrition.model_validate(row) for row in rows]
    zero = Decimal("0")
    totals = FoodEntrySummary(
        calories=sum((row.calories for row in days), zero),
        protein=sum((row.protein for row in days), zero),
        fat=sum((row.fat for row in days), zero),
        carbs=sum((row.carbs for row in days), zero),
    )
    return NutritionAnalytics(
        start=start,
        end=end,
        timezone_name=timezone_name,
        days=days,
        totals=totals,
        averages=FoodEntrySummary(
            calories=totals.calories / count,
            protein=totals.protein / count,
            fat=totals.fat / count,
            carbs=totals.carbs / count,
        ),
    )

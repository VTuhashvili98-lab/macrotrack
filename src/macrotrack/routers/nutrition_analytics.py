from typing import Annotated

from fastapi import APIRouter, Query

from macrotrack.dependencies import CurrentUser, DatabaseSession, no_store
from macrotrack.schemas.nutrition_analytics import NutritionAnalytics
from macrotrack.schemas.time import CalendarDate
from macrotrack.services.nutrition_analytics import get_nutrition_analytics

router = APIRouter(
    prefix="/nutrition-analytics",
    tags=["Nutrition analytics"],
    dependencies=[no_store],
)


@router.get("", response_model=NutritionAnalytics)
def read_analytics(
    start: Annotated[CalendarDate, Query(description="First local date, inclusive.")],
    end: Annotated[CalendarDate, Query(description="Local end date, exclusive.")],
    timezone_name: Annotated[str, Query(min_length=1, max_length=255)],
    user: CurrentUser,
    session: DatabaseSession,
) -> NutritionAnalytics:
    """Return daily totals and averages over 1 to 366 days, including empty days."""
    return get_nutrition_analytics(session, user.id, start, end, timezone_name)

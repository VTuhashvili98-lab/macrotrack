from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.dependencies import CurrentUser, DatabaseSession, no_store
from macrotrack.schemas.nutrition_goal import (
    NutritionGoalRead,
    NutritionGoalVersion,
    NutritionGoalWrite,
)
from macrotrack.schemas.nutrition_progress import NutritionProgressRead
from macrotrack.schemas.time import CalendarDate
from macrotrack.services.nutrition_goals import (
    delete_nutrition_goal,
    get_nutrition_goal,
    list_nutrition_goal_history,
    upsert_nutrition_goal,
)
from macrotrack.services.nutrition_progress import get_nutrition_progress
from macrotrack.time_utils import ProgressPeriod

router = APIRouter(
    prefix="/nutrition-goals",
    tags=["Nutrition goals"],
    dependencies=[no_store],
)


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Nutrition goal not found",
        headers={"Cache-Control": "no-store"},
    )


@router.get("", response_model=NutritionGoalRead)
def read_goal(user: CurrentUser, session: DatabaseSession) -> NutritionGoalRead:
    goal = get_nutrition_goal(session, user.id)
    if goal is None:
        raise _not_found()
    return goal


@router.put("", response_model=NutritionGoalRead)
def write_goal(
    data: NutritionGoalWrite,
    user: CurrentUser,
    session: DatabaseSession,
) -> NutritionGoalRead:
    return upsert_nutrition_goal(session, user.id, data)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(user: CurrentUser, session: DatabaseSession) -> None:
    if not delete_nutrition_goal(session, user.id):
        raise _not_found()


@router.get("/history", response_model=list[NutritionGoalVersion])
def read_goal_history(
    user: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0,
) -> list[NutritionGoalVersion]:
    return list_nutrition_goal_history(session, user.id, limit=limit, offset=offset)


@router.get("/progress", response_model=NutritionProgressRead)
def read_progress(
    day: Annotated[CalendarDate, Query()],
    timezone_name: Annotated[str, Query(min_length=1, max_length=255)],
    user: CurrentUser,
    session: DatabaseSession,
    period: Annotated[
        ProgressPeriod,
        Query(description="Calendar period containing day. Weeks start on Monday."),
    ] = "day",
) -> NutritionProgressRead:
    progress = get_nutrition_progress(session, user.id, day, timezone_name, period)
    if progress is None:
        raise _not_found()
    return progress

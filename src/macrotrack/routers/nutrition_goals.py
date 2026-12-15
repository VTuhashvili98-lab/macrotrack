from fastapi import APIRouter, HTTPException, status

from macrotrack.dependencies import CurrentUser, DatabaseSession, no_store
from macrotrack.schemas.nutrition_goal import NutritionGoalRead, NutritionGoalWrite
from macrotrack.services.nutrition_goals import (
    delete_nutrition_goal,
    get_nutrition_goal,
    upsert_nutrition_goal,
)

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

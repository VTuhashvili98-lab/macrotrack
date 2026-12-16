from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.dependencies import CurrentUser, DatabaseSession, PathId, no_store
from macrotrack.schemas.food_copy import CopyRequest, CopyResult
from macrotrack.schemas.food_entry import (
    FoodEntryCreate,
    FoodEntryRead,
    FoodEntrySummary,
    FoodEntryUpdate,
    MealSummary,
    MealType,
)
from macrotrack.schemas.time import UtcTimestamp
from macrotrack.services.food_copy import copy_food_entries
from macrotrack.services.food_entries import (
    ProductNotFoundError,
    create_food_entry,
    delete_food_entry,
    get_food_entry,
    list_food_entries,
    summarize_food_entries,
    summarize_meals,
    update_food_entry,
)
from macrotrack.services.recipes import RecipeNotFound

router = APIRouter(
    prefix="/food-entries",
    tags=["Food diary"],
    dependencies=[no_store],
)


def _not_found(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=detail,
        headers={"Cache-Control": "no-store"},
    )


@router.post(
    "",
    response_model=FoodEntryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_entry(
    data: FoodEntryCreate,
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntryRead:
    try:
        return create_food_entry(session, user.id, data)
    except ProductNotFoundError as exc:
        raise _not_found("Product not found") from exc
    except RecipeNotFound as exc:
        raise _not_found("Recipe not found") from exc


@router.get("", response_model=list[FoodEntryRead])
def list_entries(
    start: Annotated[UtcTimestamp, Query()],
    end: Annotated[UtcTimestamp, Query()],
    user: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0,
    meal_type: Annotated[MealType | None, Query()] = None,
) -> list[FoodEntryRead]:
    return list_food_entries(
        session, user.id, start, end, limit=limit, offset=offset, meal_type=meal_type
    )


@router.get("/summary", response_model=FoodEntrySummary)
def summarize_entries(
    start: Annotated[UtcTimestamp, Query()],
    end: Annotated[UtcTimestamp, Query()],
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntrySummary:
    return summarize_food_entries(session, user.id, start, end)


@router.get("/summary/by-meal", response_model=list[MealSummary])
def read_meal_summary(
    start: Annotated[UtcTimestamp, Query()],
    end: Annotated[UtcTimestamp, Query()],
    user: CurrentUser,
    session: DatabaseSession,
) -> list[MealSummary]:
    return summarize_meals(session, user.id, start, end)


@router.post("/copy", response_model=CopyResult, status_code=status.HTTP_201_CREATED)
def copy_entries(
    data: CopyRequest, user: CurrentUser, session: DatabaseSession
) -> CopyResult:
    result = copy_food_entries(session, user.id, data)
    if result is None:
        raise _not_found("No food entries found to copy")
    return result


@router.get("/{entry_id}", response_model=FoodEntryRead)
def read_entry(
    entry_id: PathId,
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntryRead:
    entry = get_food_entry(session, user.id, entry_id)
    if entry is None:
        raise _not_found("Food entry not found")
    return entry


@router.patch("/{entry_id}", response_model=FoodEntryRead)
def update_entry(
    entry_id: PathId,
    data: FoodEntryUpdate,
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntryRead:
    try:
        entry = update_food_entry(session, user.id, entry_id, data)
    except ProductNotFoundError as exc:
        raise _not_found("Product not found") from exc
    except RecipeNotFound as exc:
        raise _not_found("Recipe not found") from exc

    if entry is None:
        raise _not_found("Food entry not found")
    return entry


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: PathId,
    user: CurrentUser,
    session: DatabaseSession,
) -> None:
    if not delete_food_entry(session, user.id, entry_id):
        raise _not_found("Food entry not found")

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from macrotrack.auth import get_current_user
from macrotrack.database import get_session
from macrotrack.models.user import User
from macrotrack.schemas.food_entry import (
    FoodEntryCreate,
    FoodEntryRead,
    FoodEntryUpdate,
)
from macrotrack.services.food_entries import (
    ProductNotFoundError,
    create_food_entry,
    delete_food_entry,
    get_food_entry,
    list_food_entries,
    update_food_entry,
)

EntryId = Annotated[int, Path(ge=1, le=2_147_483_647)]
CurrentUser = Annotated[User, Depends(get_current_user)]
DatabaseSession = Annotated[Session, Depends(get_session)]


def prevent_caching(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/food-entries",
    tags=["Food diary"],
    dependencies=[Depends(prevent_caching)],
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


@router.get("", response_model=list[FoodEntryRead])
def list_entries(
    start: Annotated[AwareDatetime, Query()],
    end: Annotated[AwareDatetime, Query()],
    user: CurrentUser,
    session: DatabaseSession,
) -> list[FoodEntryRead]:
    if start >= end:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Start must be before end",
            headers={"Cache-Control": "no-store"},
        )

    return list_food_entries(session, user.id, start, end)


@router.get("/{entry_id}", response_model=FoodEntryRead)
def read_entry(
    entry_id: EntryId,
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntryRead:
    entry = get_food_entry(session, user.id, entry_id)
    if entry is None:
        raise _not_found("Food entry not found")
    return entry


@router.patch("/{entry_id}", response_model=FoodEntryRead)
def update_entry(
    entry_id: EntryId,
    data: FoodEntryUpdate,
    user: CurrentUser,
    session: DatabaseSession,
) -> FoodEntryRead:
    try:
        entry = update_food_entry(session, user.id, entry_id, data)
    except ProductNotFoundError as exc:
        raise _not_found("Product not found") from exc

    if entry is None:
        raise _not_found("Food entry not found")
    return entry


@router.delete("/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(
    entry_id: EntryId,
    user: CurrentUser,
    session: DatabaseSession,
) -> None:
    if not delete_food_entry(session, user.id, entry_id):
        raise _not_found("Food entry not found")

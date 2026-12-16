from collections.abc import Iterator
from contextlib import contextmanager
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.dependencies import CurrentUser, DatabaseSession, no_store
from macrotrack.schemas.recipe import RecipeCreate, RecipeRead, RecipeUpdate
from macrotrack.services import recipes

router = APIRouter(prefix="/recipes", tags=["Recipes"], dependencies=[no_store])
RecipeId = Annotated[int, Path(ge=1, le=2_147_483_647)]


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except recipes.RecipeNotFound as exc:
        raise HTTPException(404, "Recipe not found") from exc
    except recipes.UnknownIngredient as exc:
        raise HTTPException(404, "Product not found") from exc


@router.post("", status_code=201)
def create_recipe(
    data: RecipeCreate, user: CurrentUser, session: DatabaseSession
) -> RecipeRead:
    with _errors():
        return recipes.save_recipe(session, user.id, data)


@router.get("")
def list_recipes(
    user: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0,
) -> list[RecipeRead]:
    return recipes.read_recipes(session, user.id, limit=limit, offset=offset)


@router.get("/{recipe_id}")
def get_recipe(
    recipe_id: RecipeId,
    user: CurrentUser,
    session: DatabaseSession,
    grams: Annotated[
        Decimal | None, Query(gt=0, max_digits=8, decimal_places=2)
    ] = None,
) -> RecipeRead:
    with _errors():
        return recipes.get_recipe(session, user.id, recipe_id, grams)


@router.patch("/{recipe_id}")
def update_recipe(
    recipe_id: RecipeId, data: RecipeUpdate, user: CurrentUser, session: DatabaseSession
) -> RecipeRead:
    with _errors():
        return recipes.save_recipe(session, user.id, data, recipe_id)


@router.delete("/{recipe_id}", status_code=204)
def delete_recipe(
    recipe_id: RecipeId, user: CurrentUser, session: DatabaseSession
) -> None:
    with _errors():
        recipes.delete_recipe(session, user.id, recipe_id)

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.dependencies import CurrentUser, DatabaseSession, PathId, no_store
from macrotrack.schemas.product import ProductRead
from macrotrack.services.favorites import add_favorite, remove_favorite
from macrotrack.services.products import InvalidProductSearchError, list_products

router = APIRouter(prefix="/favorites", tags=["Favorites"], dependencies=[no_store])


@router.get("", response_model=list[ProductRead])
def list_favorites(
    user: CurrentUser,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    offset: Annotated[int, Query(ge=0, le=MAX_PAGE_OFFSET)] = 0,
    search: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=200,
            description="Match name and brand words by prefix, ignoring case and е/ё. Results are ranked by relevance.",
        ),
    ] = None,
) -> list[ProductRead]:
    try:
        return list_products(
            session,
            favorite_user_id=user.id,
            limit=limit,
            offset=offset,
            search=search,
        )
    except InvalidProductSearchError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            headers={"Cache-Control": "no-store"},
        ) from exc


@router.put("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def save_favorite(
    product_id: PathId, user: CurrentUser, session: DatabaseSession
) -> None:
    if not add_favorite(session, user.id, product_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
            headers={"Cache-Control": "no-store"},
        )


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_favorite(
    product_id: PathId, user: CurrentUser, session: DatabaseSession
) -> None:
    remove_favorite(session, user.id, product_id)

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.dependencies import DatabaseSession, PathId, admin_required
from macrotrack.schemas.product import ProductCreate, ProductRead, ProductUpdate
from macrotrack.services import products
from macrotrack.services.products import (
    DuplicateProductError,
    InvalidProductSearchError,
    ProductInUseError,
)

router = APIRouter(prefix="/products", tags=["Products"])


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Product not found",
    )


@router.get("", response_model=list[ProductRead])
def get_products(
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
        return products.list_products(
            session, limit=limit, offset=offset, search=search
        )
    except InvalidProductSearchError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.get("/{product_id}", response_model=ProductRead)
def get_product(product_id: PathId, session: DatabaseSession) -> ProductRead:
    product = products.get_product(session, product_id)
    if product is None:
        raise _not_found()
    return product


@router.post(
    "",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[admin_required],
)
def create_product(data: ProductCreate, session: DatabaseSession) -> ProductRead:
    try:
        return products.create_product(session, data)
    except DuplicateProductError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc


@router.patch(
    "/{product_id}",
    response_model=ProductRead,
    dependencies=[admin_required],
)
def update_product(
    product_id: PathId, data: ProductUpdate, session: DatabaseSession
) -> ProductRead:
    try:
        product = products.update_product(session, product_id, data)
    except DuplicateProductError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    if product is None:
        raise _not_found()
    return product


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[admin_required],
)
def delete_product(product_id: PathId, session: DatabaseSession) -> None:
    try:
        deleted = products.delete_product(session, product_id)
    except ProductInUseError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    if not deleted:
        raise _not_found()

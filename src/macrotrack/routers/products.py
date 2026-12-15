from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from macrotrack.auth import require_admin
from macrotrack.dependencies import DatabaseSession
from macrotrack.models.product import Product
from macrotrack.schemas.product import ProductCreate, ProductRead, ProductUpdate

ProductId = Annotated[int, Path(ge=1, le=2_147_483_647)]

router = APIRouter(prefix="/products", tags=["Products"])


@router.get("", response_model=list[ProductRead])
def get_products(
    session: DatabaseSession,
) -> list[Product]:
    return list(session.scalars(select(Product)).all())


@router.get("/{product_id}", response_model=ProductRead)
def get_product(
    product_id: ProductId,
    session: DatabaseSession,
) -> Product:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found",
        )

    return product


@router.post(
    "",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
def create_product(
    data: ProductCreate,
    session: DatabaseSession,
) -> Product:
    product = Product(**data.model_dump())

    session.add(product)

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_products_name":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product name already exists",
            ) from exc

        raise

    session.refresh(product)

    return product


@router.patch(
    "/{product_id}",
    response_model=ProductRead,
    dependencies=[Depends(require_admin)],
)
def update_product(
    product_id: ProductId,
    data: ProductUpdate,
    session: DatabaseSession,
) -> Product:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    update_data = data.model_dump(exclude_unset=True)

    for field_name, value in update_data.items():
        setattr(product, field_name, value)

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_products_name":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product name already exists",
            ) from exc

        raise

    session.refresh(product)

    return product


@router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def delete_product(
    product_id: ProductId,
    session: DatabaseSession,
) -> None:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    session.delete(product)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        if constraint_name == "food_entries_product_id_fkey":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product is used in food entries",
            ) from exc
        raise

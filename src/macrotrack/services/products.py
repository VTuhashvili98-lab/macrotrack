from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.config import DEFAULT_PAGE_SIZE, MAX_PAGE_OFFSET, MAX_PAGE_SIZE
from macrotrack.database import write_transaction
from macrotrack.models.favorite_product import FavoriteProduct
from macrotrack.models.product import Product
from macrotrack.schemas.product import (
    ProductCreate,
    ProductRead,
    ProductUpdate,
    normalize_product_text,
)


class DuplicateProductError(Exception):
    pass


class ProductInUseError(Exception):
    pass


class InvalidProductSearchError(ValueError):
    pass


@contextmanager
def _transaction(session: Session) -> Iterator[None]:
    try:
        with write_transaction(session):
            yield

    except IntegrityError as exc:
        constraint_name = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None
        )
        if constraint_name == "uq_products_identity":
            raise DuplicateProductError(
                "A product with the same name, brand and nutritional values already exists"
            ) from exc
        if constraint_name == "fk_recipe_product":
            raise ProductInUseError("Product is used in recipes") from exc
        if constraint_name == "food_entries_product_id_fkey":
            raise ProductInUseError("Product is used in food entries") from exc
        raise


def list_products(
    session: Session,
    *,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    search: str | None = None,
    favorite_user_id: int | None = None,
) -> list[ProductRead]:
    if not 1 <= limit <= MAX_PAGE_SIZE or not 0 <= offset <= MAX_PAGE_OFFSET:
        raise ValueError("Invalid product pagination")

    statement = select(Product)
    if favorite_user_id is not None:
        statement = statement.join(
            FavoriteProduct, FavoriteProduct.product_id == Product.id
        ).where(FavoriteProduct.user_id == favorite_user_id)
    if search is not None:
        try:
            normalized = normalize_product_text(search)
        except ValueError as exc:
            raise InvalidProductSearchError(str(exc)) from exc
        if not isinstance(normalized, str) or not normalized or len(search) > 200:
            raise InvalidProductSearchError("Invalid product search")
        search = normalized
        statement = statement.where(
            or_(
                Product.name.icontains(search, autoescape=True),
                Product.brand.icontains(search, autoescape=True),
            )
        )
    statement = (
        statement.order_by(func.lower(Product.name), Product.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        ProductRead.model_validate(product) for product in session.scalars(statement)
    ]


def get_product(session: Session, product_id: int) -> ProductRead | None:
    product = session.get(Product, product_id)
    return ProductRead.model_validate(product) if product is not None else None


def create_product(session: Session, data: ProductCreate) -> ProductRead:
    product = Product(**data.model_dump())
    with _transaction(session):
        session.add(product)
        session.flush()
        session.refresh(product)
        result = ProductRead.model_validate(product)
    return result


def update_product(
    session: Session, product_id: int, data: ProductUpdate
) -> ProductRead | None:
    with _transaction(session):
        product = session.scalar(
            select(Product)
            .where(Product.id == product_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if product is None:
            return None
        for field_name, value in data.model_dump(exclude_unset=True).items():
            setattr(product, field_name, value)
        session.flush()
        session.refresh(product)
        result = ProductRead.model_validate(product)
    return result


def delete_product(session: Session, product_id: int) -> bool:
    with _transaction(session):
        product = session.scalar(
            select(Product)
            .where(Product.id == product_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if product is None:
            return False
        session.delete(product)
    return True

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.schemas.product import ProductCreate, ProductRead, ProductUpdate


class ProductNameConflictError(Exception):
    pass


class ProductInUseError(Exception):
    pass


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        constraint_name = getattr(
            getattr(exc.orig, "diag", None), "constraint_name", None
        )
        if constraint_name == "uq_products_name":
            raise ProductNameConflictError("Product name already exists") from exc
        if constraint_name == "food_entries_product_id_fkey":
            raise ProductInUseError("Product is used in food entries") from exc
        raise
    except Exception:
        session.rollback()
        raise


def list_products(session: Session) -> list[ProductRead]:
    return [
        ProductRead.model_validate(product)
        for product in session.scalars(select(Product))
    ]


def get_product(session: Session, product_id: int) -> ProductRead | None:
    product = session.get(Product, product_id)
    return ProductRead.model_validate(product) if product is not None else None


def create_product(session: Session, data: ProductCreate) -> ProductRead:
    product = Product(**data.model_dump())
    session.add(product)
    _commit(session)
    session.refresh(product)
    return ProductRead.model_validate(product)


def update_product(
    session: Session, product_id: int, data: ProductUpdate
) -> ProductRead | None:
    product = session.get(Product, product_id)
    if product is None:
        return None

    for field_name, value in data.model_dump(exclude_unset=True).items():
        setattr(product, field_name, value)

    _commit(session)
    session.refresh(product)
    return ProductRead.model_validate(product)


def delete_product(session: Session, product_id: int) -> bool:
    product = session.get(Product, product_id)
    if product is None:
        return False

    session.delete(product)
    _commit(session)
    return True

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.product import Product
from macrotrack.schemas.product import ProductCreate, ProductRead, ProductUpdate


DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 100
MAX_PAGE_OFFSET = 2_147_483_647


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
        if constraint_name == "uq_products_name_lower":
            raise ProductNameConflictError("Product name already exists") from exc
        if constraint_name == "food_entries_product_id_fkey":
            raise ProductInUseError("Product is used in food entries") from exc
        raise
    except Exception:
        session.rollback()
        raise


def list_products(
    session: Session,
    *,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
    search: str | None = None,
) -> list[ProductRead]:
    if not 1 <= limit <= MAX_PAGE_SIZE or not 0 <= offset <= MAX_PAGE_OFFSET:
        raise ValueError("Invalid product pagination")

    statement = select(Product)
    if search is not None:
        search = " ".join(search.split())
        if not search or len(search) > 200:
            raise ValueError("Invalid product search")
        statement = statement.where(
            Product.name.icontains(search, autoescape=True)
        )
    statement = (
        statement.order_by(func.lower(Product.name), Product.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        ProductRead.model_validate(product)
        for product in session.scalars(statement)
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

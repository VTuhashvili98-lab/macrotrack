from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.models.favorite_product import FavoriteProduct


def add_favorite(session: Session, user_id: int, product_id: int) -> bool:
    """Return False only when the product does not exist."""
    statement = (
        insert(FavoriteProduct)
        .values(user_id=user_id, product_id=product_id)
        .on_conflict_do_nothing(
            index_elements=[FavoriteProduct.user_id, FavoriteProduct.product_id]
        )
    )
    try:
        session.execute(statement)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) == "fk_favorites_product":
            return False
        raise
    except Exception:
        session.rollback()
        raise
    return True


def remove_favorite(session: Session, user_id: int, product_id: int) -> None:
    statement = delete(FavoriteProduct).where(
        FavoriteProduct.user_id == user_id,
        FavoriteProduct.product_id == product_id,
    )
    try:
        session.execute(statement)
        session.commit()
    except Exception:
        session.rollback()
        raise

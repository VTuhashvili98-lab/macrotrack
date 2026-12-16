from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from macrotrack.models.base import Base


class FavoriteProduct(Base):
    __tablename__ = "favorite_products"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", name="fk_favorites_product", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    )

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from macrotrack.models.base import Base


class FoodEntry(Base):
    __tablename__ = "food_entries"

    __table_args__ = (
        CheckConstraint(
            "grams > 0 AND grams <= 999999.99",
            name="ck_food_entries_grams_valid",
        ),
        CheckConstraint(
            "meal_type IN ('breakfast', 'lunch', 'dinner', 'snack', 'unassigned')",
            name="ck_food_entries_meal_type",
        ),
        CheckConstraint(
            "(product_id IS NOT NULL AND product_name IS NOT NULL AND "
            "recipe_id IS NULL AND recipe_name IS NULL) OR "
            "(product_id IS NULL AND product_name IS NULL AND "
            "recipe_id IS NOT NULL AND recipe_id > 0 AND recipe_name IS NOT NULL)",
            name="ck_food_entries_source",
        ),
        CheckConstraint(
            "calories_per_100g BETWEEN 0 AND 9999999999999999.99 AND "
            "protein_per_100g BETWEEN 0 AND 9999999999999999.99 AND "
            "fat_per_100g BETWEEN 0 AND 9999999999999999.99 AND "
            "carbs_per_100g BETWEEN 0 AND 9999999999999999.99",
            name="ck_food_entries_snapshot",
        ),
        Index("ix_food_entries_user_id_eaten_at", "user_id", "eaten_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )

    # Historical recipe identity, deliberately not a foreign key: deleting a
    # recipe must not invalidate its diary entries or copies.
    recipe_id: Mapped[int | None]
    product_name: Mapped[str | None] = mapped_column(String(200))
    recipe_name: Mapped[str | None] = mapped_column(String(200))
    calories_per_100g: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    protein_per_100g: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    fat_per_100g: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    carbs_per_100g: Mapped[Decimal] = mapped_column(Numeric(18, 2))

    meal_type: Mapped[str] = mapped_column(
        String(16), server_default="unassigned", nullable=False
    )

    grams: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)

    eaten_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

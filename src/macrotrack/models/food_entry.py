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
            "calories_per_100g BETWEEN 0 AND 999999.99 AND "
            "protein_per_100g BETWEEN 0 AND 999999.99 AND "
            "fat_per_100g BETWEEN 0 AND 999999.99 AND "
            "carbs_per_100g BETWEEN 0 AND 999999.99",
            name="ck_food_entries_snapshot",
        ),
        Index("ix_food_entries_user_id_eaten_at", "user_id", "eaten_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    product_name: Mapped[str] = mapped_column(String(200))
    calories_per_100g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    protein_per_100g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    fat_per_100g: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    carbs_per_100g: Mapped[Decimal] = mapped_column(Numeric(8, 2))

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

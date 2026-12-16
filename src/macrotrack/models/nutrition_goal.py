from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column

from macrotrack.models.base import Base


class NutritionGoal(Base):
    __tablename__ = "nutrition_goals"

    __table_args__ = (
        CheckConstraint(
            "calories > 0 AND calories <= 999999.99",
            name="ck_nutrition_goals_calories_valid",
        ),
        CheckConstraint(
            "protein >= 0 AND protein <= 999999.99",
            name="ck_nutrition_goals_protein_valid",
        ),
        CheckConstraint(
            "fat >= 0 AND fat <= 999999.99",
            name="ck_nutrition_goals_fat_valid",
        ),
        CheckConstraint(
            "carbs >= 0 AND carbs <= 999999.99",
            name="ck_nutrition_goals_carbs_valid",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
        autoincrement=False,
    )

    calories: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    protein: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    fat: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)
    carbs: Mapped[Decimal] = mapped_column(Numeric(8, 2), nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class NutritionGoalHistory(Base):
    """Closed versions; the current goal's updated_at is its open interval start."""

    __tablename__ = "nutrition_goal_history"
    __table_args__ = (
        CheckConstraint("valid_until > valid_from", name="ck_goal_history_interval"),
        CheckConstraint(
            "calories > 0 AND calories <= 999999.99",
            name="ck_goal_history_calories",
        ),
        CheckConstraint(
            "protein >= 0 AND protein <= 999999.99", name="ck_goal_history_protein"
        ),
        CheckConstraint("fat >= 0 AND fat <= 999999.99", name="ck_goal_history_fat"),
        CheckConstraint(
            "carbs >= 0 AND carbs <= 999999.99", name="ck_goal_history_carbs"
        ),
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    valid_from: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True
    )
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    calories: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    protein: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    fat: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    carbs: Mapped[Decimal] = mapped_column(Numeric(8, 2))

"""add nutrition goals table

Revision ID: a7d29e4c61b8
Revises: 8f4a2d19b7c3
Create Date: 2026-12-15

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7d29e4c61b8"
down_revision: Union[str, Sequence[str], None] = "8f4a2d19b7c3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "nutrition_goals",
        sa.Column("user_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("calories", sa.Numeric(8, 2), nullable=False),
        sa.Column("protein", sa.Numeric(8, 2), nullable=False),
        sa.Column("fat", sa.Numeric(8, 2), nullable=False),
        sa.Column("carbs", sa.Numeric(8, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "calories > 0 AND calories <= 999999.99",
            name="ck_nutrition_goals_calories_valid",
        ),
        sa.CheckConstraint(
            "protein >= 0 AND protein <= 999999.99",
            name="ck_nutrition_goals_protein_valid",
        ),
        sa.CheckConstraint(
            "fat >= 0 AND fat <= 999999.99",
            name="ck_nutrition_goals_fat_valid",
        ),
        sa.CheckConstraint(
            "carbs >= 0 AND carbs <= 999999.99",
            name="ck_nutrition_goals_carbs_valid",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("nutrition_goals")

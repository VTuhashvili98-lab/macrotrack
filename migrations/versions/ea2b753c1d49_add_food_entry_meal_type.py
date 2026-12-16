"""Categorize diary entries without guessing the meal for existing rows."""

import sqlalchemy as sa
from alembic import op

revision = "ea2b753c1d49"
down_revision = "b83f2c9d41e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "food_entries",
        sa.Column(
            "meal_type", sa.String(16), server_default="unassigned", nullable=False
        ),
    )
    op.create_check_constraint(
        "ck_food_entries_meal_type",
        "food_entries",
        "meal_type IN ('breakfast', 'lunch', 'dinner', 'snack', 'unassigned')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_food_entries_meal_type", "food_entries", type_="check")
    op.drop_column("food_entries", "meal_type")

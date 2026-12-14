"""add food entries table

Revision ID: 8f4a2d19b7c3
Revises: c2413fe69254
Create Date: 2026-12-14

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "8f4a2d19b7c3"
down_revision: Union[str, Sequence[str], None] = "c2413fe69254"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "food_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("grams", sa.Numeric(8, 2), nullable=False),
        sa.Column("eaten_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "grams > 0 AND grams <= 999999.99",
            name="ck_food_entries_grams_valid",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_food_entries_user_id_eaten_at",
        "food_entries",
        ["user_id", "eaten_at"],
        unique=False,
    )
    op.create_index(
        "ix_food_entries_product_id",
        "food_entries",
        ["product_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_food_entries_product_id", table_name="food_entries")
    op.drop_index("ix_food_entries_user_id_eaten_at", table_name="food_entries")
    op.drop_table("food_entries")

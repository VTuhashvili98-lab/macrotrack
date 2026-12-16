"""Add per-user product favorites."""

import sqlalchemy as sa
from alembic import op

revision = "a9c47b85e213"
down_revision = "ea2b753c1d49"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "favorite_products",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("user_id", "product_id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name="fk_favorites_product",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_favorite_products_product_id", "favorite_products", ["product_id"]
    )


def downgrade() -> None:
    op.drop_table("favorite_products")

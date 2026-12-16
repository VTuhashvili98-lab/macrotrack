"""Add personal recipes and ingredients."""

import sqlalchemy as sa
from alembic import op

revision = "b3d4e917f628"
down_revision = "a9c47b85e213"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recipes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("cooked_weight_grams", sa.Numeric(8, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("cooked_weight_grams > 0", name="ck_recipes_weight"),
    )
    op.create_index("ix_recipes_user_id", "recipes", ["user_id"])
    op.create_table(
        "recipe_ingredients",
        sa.Column(
            "recipe_id",
            sa.Integer(),
            sa.ForeignKey("recipes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", name="fk_recipe_product", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("grams", sa.Numeric(8, 2), nullable=False),
        sa.CheckConstraint("grams > 0", name="ck_recipe_ingredients_grams"),
    )
    op.create_index(
        "ix_recipe_ingredients_product_id", "recipe_ingredients", ["product_id"]
    )


def downgrade() -> None:
    op.drop_table("recipe_ingredients")
    op.drop_table("recipes")

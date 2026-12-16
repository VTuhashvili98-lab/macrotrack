"""Support historical recipe portions in food entries."""

import sqlalchemy as sa
from alembic import op

revision = "f2a1e7c803bd"
down_revision = "d4fc682b9a10"
branch_labels = None
depends_on = None

NUTRIENTS = ("calories_per_100g", "protein_per_100g", "fat_per_100g", "carbs_per_100g")
TABLE = "food_entries"


def _snapshot_constraint(maximum: str) -> None:
    op.create_check_constraint(
        "ck_food_entries_snapshot",
        TABLE,
        " AND ".join(f"{name} BETWEEN 0 AND {maximum}" for name in NUTRIENTS),
    )


def upgrade() -> None:
    op.add_column(TABLE, sa.Column("recipe_id", sa.Integer()))
    op.add_column(TABLE, sa.Column("recipe_name", sa.String(200)))
    op.alter_column(TABLE, "product_id", nullable=True)
    op.alter_column(TABLE, "product_name", nullable=True)
    op.create_check_constraint(
        "ck_food_entries_source",
        TABLE,
        "(product_id IS NOT NULL AND product_name IS NOT NULL AND "
        "recipe_id IS NULL AND recipe_name IS NULL) OR "
        "(product_id IS NULL AND product_name IS NULL AND "
        "recipe_id IS NOT NULL AND recipe_id > 0 AND recipe_name IS NOT NULL)",
    )
    # A recipe can concentrate up to 100 ingredients into a small cooked weight.
    op.drop_constraint("ck_food_entries_snapshot", TABLE, type_="check")
    for name in NUTRIENTS:
        op.alter_column(TABLE, name, type_=sa.Numeric(18, 2))
    _snapshot_constraint("9999999999999999.99")


def downgrade() -> None:
    # The old schema cannot represent recipe history. Never discard it silently.
    op.execute("""
        DO $migration$
        BEGIN
            IF EXISTS (SELECT 1 FROM food_entries WHERE recipe_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while recipe diary entries exist';
            END IF;
        END;
        $migration$
    """)
    op.drop_constraint("ck_food_entries_source", TABLE, type_="check")
    op.drop_constraint("ck_food_entries_snapshot", TABLE, type_="check")
    for name in NUTRIENTS:
        op.alter_column(TABLE, name, type_=sa.Numeric(8, 2))
    _snapshot_constraint("999999.99")
    op.alter_column(TABLE, "product_name", nullable=False)
    op.alter_column(TABLE, "product_id", nullable=False)
    op.drop_column(TABLE, "recipe_name")
    op.drop_column(TABLE, "recipe_id")

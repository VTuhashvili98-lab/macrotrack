"""Freeze product names and nutrients per 100 g in the diary."""

import sqlalchemy as sa
from alembic import op

revision = "d4fc682b9a10"
down_revision = "b3d4e917f628"
branch_labels = None
depends_on = None

NUTRIENTS = ("calories_per_100g", "protein_per_100g", "fat_per_100g", "carbs_per_100g")


def upgrade() -> None:
    op.add_column("food_entries", sa.Column("product_name", sa.String(200)))
    for name in NUTRIENTS:
        op.add_column("food_entries", sa.Column(name, sa.Numeric(8, 2)))

    # Earlier catalog versions were never recorded. Use one consistent snapshot.
    op.execute("""
        UPDATE food_entries AS e
        SET product_name = p.name,
            calories_per_100g = p.calories,
            protein_per_100g = p.protein,
            fat_per_100g = p.fat,
            carbs_per_100g = p.carbs
        FROM products AS p
        WHERE p.id = e.product_id
    """)
    for name in ("product_name", *NUTRIENTS):
        op.alter_column("food_entries", name, nullable=False)
    op.create_check_constraint(
        "ck_food_entries_snapshot",
        "food_entries",
        " AND ".join(f"{name} BETWEEN 0 AND 999999.99" for name in NUTRIENTS),
    )


def downgrade() -> None:
    op.drop_constraint("ck_food_entries_snapshot", "food_entries", type_="check")
    for name in (*NUTRIENTS, "product_name"):
        op.drop_column("food_entries", name)

"""Allow products with the same name and distinct brands or nutritional values."""

import sqlalchemy as sa
from alembic import op

revision = "c47d5b26af31"
down_revision = "b34e6f18d210"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Match str.split() for legacy brands even under a non-Unicode locale.
    whitespace = [
        *range(9, 14),
        *range(28, 33),
        133,
        160,
        5760,
        *range(8192, 8203),
        8232,
        8233,
        8239,
        8287,
        12288,
    ]
    characters = " || ".join(f"chr({code})" for code in whitespace)
    op.execute("LOCK TABLE products IN SHARE ROW EXCLUSIVE MODE")
    op.execute(f"""
        WITH normalized AS (
            SELECT id, NULLIF(btrim(regexp_replace(
                translate(brand, {characters}, repeat(' ', {len(whitespace)})),
                ' +', ' ', 'g'
            )), '') AS brand
            FROM products WHERE brand IS NOT NULL
        )
        UPDATE products AS p SET brand = n.brand
        FROM normalized AS n WHERE p.id = n.id AND p.brand IS DISTINCT FROM n.brand
    """)
    op.create_index(
        "uq_products_identity",
        "products",
        [
            sa.text("lower(name)"),
            sa.text("lower(brand)"),
            "calories",
            "protein",
            "fat",
            "carbs",
        ],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )
    op.drop_index("uq_products_name_lower", table_name="products")


def downgrade() -> None:
    # Fail atomically if names are shared. Never remove or rename catalog rows.
    op.create_index(
        "uq_products_name_lower", "products", [sa.text("lower(name)")], unique=True
    )
    op.drop_index("uq_products_identity", table_name="products")

"""Normalize product names and enforce case-insensitive uniqueness."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b83f2c9d41e6"
down_revision: str | None = "a7d29e4c61b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    # Prevent concurrent writes while validating and normalizing existing names.
    connection.execute(sa.text("LOCK TABLE products IN ACCESS EXCLUSIVE MODE"))
    rows = connection.execute(sa.text("SELECT id, name FROM products")).all()
    normalized = [(row.id, " ".join(row.name.split())) for row in rows]
    if any(not name for _, name in normalized):
        raise RuntimeError("Resolve blank product names before migration")

    op.drop_constraint("uq_products_name", "products", type_="unique")
    for product_id, name in normalized:
        connection.execute(
            sa.text("UPDATE products SET name = :name WHERE id = :id"),
            {"name": name, "id": product_id},
        )

    duplicate = connection.execute(
        sa.text(
            "SELECT lower(name) FROM products GROUP BY lower(name) "
            "HAVING count(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError("Resolve duplicate normalized product names before migration")

    op.create_index(
        "uq_products_name_lower", "products", [sa.text("lower(name)")], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_products_name_lower", table_name="products")
    op.create_unique_constraint("uq_products_name", "products", ["name"])

"""Normalize product names and enforce case-insensitive uniqueness."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import context, op

revision: str = "b83f2c9d41e6"
down_revision: str | None = "a7d29e4c61b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    connection = op.get_bind()
    # Prevent concurrent writes while validating and normalizing existing names.
    connection.execute(sa.text("LOCK TABLE products IN ACCESS EXCLUSIVE MODE"))
    op.drop_constraint("uq_products_name", "products", type_="unique")
    if context.is_offline_mode():
        _emit_normalization_sql()
    else:
        _normalize_batches(connection)

    op.create_index(
        "uq_products_name_lower", "products", [sa.text("lower(name)")], unique=True
    )


def _emit_normalization_sql() -> None:
    # Match Python str.split() independently of the PostgreSQL locale.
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
    op.execute(f"""
        WITH normalized AS (
            SELECT id, btrim(regexp_replace(
                translate(name, {characters}, repeat(' ', {len(whitespace)})),
                ' +', ' ', 'g'
            )) AS name FROM products
        )
        UPDATE products AS p SET name = n.name
        FROM normalized AS n WHERE p.id = n.id AND p.name <> n.name
    """)
    op.execute("""
        DO $normalize$
        BEGIN
            IF EXISTS (SELECT 1 FROM products WHERE name = '') THEN
                RAISE EXCEPTION 'Resolve blank product names before migration';
            END IF;
            IF EXISTS (SELECT 1 FROM products GROUP BY lower(name) HAVING count(*) > 1) THEN
                RAISE EXCEPTION 'Resolve duplicate normalized product names before migration';
            END IF;
        END;
        $normalize$
    """)


def _normalize_batches(connection: sa.Connection) -> None:
    last_id = None
    while True:
        statement = sa.text(
            "SELECT id, name FROM products ORDER BY id LIMIT 1000"
            if last_id is None
            else "SELECT id, name FROM products WHERE id > :last_id ORDER BY id LIMIT 1000"
        )
        rows = connection.execute(statement, {"last_id": last_id}).all()
        if not rows:
            break
        changes = []
        for row in rows:
            name = " ".join(row.name.split())
            if not name:
                raise RuntimeError("Resolve blank product names before migration")
            if name != row.name:
                changes.append({"id": row.id, "name": name})
        if changes:
            connection.execute(
                sa.text("UPDATE products SET name = :name WHERE id = :id"),
                changes,
            )
        last_id = rows[-1].id

    duplicate = connection.execute(
        sa.text(
            "SELECT lower(name) FROM products GROUP BY lower(name) "
            "HAVING count(*) > 1 LIMIT 1"
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Resolve duplicate normalized product names before migration"
        )


def downgrade() -> None:
    op.drop_index("uq_products_name_lower", table_name="products")
    op.create_unique_constraint("uq_products_name", "products", ["name"])

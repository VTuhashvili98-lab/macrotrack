"""Index word prefixes and clean selected imported labels without replacing IDs."""

import sqlalchemy as sa
from alembic import op

revision = "e5b9a26173cb"
down_revision = "d17b3ce49102"
branch_labels = None
depends_on = None


def _rename_usda(*, reverse: bool) -> None:
    # Match the complete reviewed identity. Leave later edits and collisions alone.
    old, new = ("label", "original") if reverse else ("original", "label")
    op.execute(f"""
        WITH labels(code, original, label, kcal, protein, fat, carbs) AS (
            VALUES
            ('170685','Гречка обжаренная сухая','Гречка сухая',346,11.73,2.71,74.95),
            ('170686','Гречка обжаренная варёная','Гречка варёная',92,3.38,0.62,19.94),
            ('170857','Сливки кофейные','Сливки для кофе 19%',195,2.96,19.10,3.66),
            ('170859','Сливки жирные для взбивания','Сливки для взбивания 36%',340,2.84,36.08,2.84),
            ('171257','Сметана','Сметана 19%',198,2.44,19.35,4.63)
        )
        UPDATE products p SET name = l.{new}
        FROM labels l JOIN product_sources s ON s.external_id = l.code
        WHERE s.source = 'usda_sr_legacy' AND p.id = s.product_id
          AND p.name = l.{old} AND p.brand IS NULL
          AND (p.calories,p.protein,p.fat,p.carbs) = (l.kcal,l.protein,l.fat,l.carbs)
          AND NOT EXISTS (
              SELECT 1 FROM products other
              WHERE lower(other.name) = lower(l.{new}) AND other.brand IS NULL
                AND (other.calories,other.protein,other.fat,other.carbs)
                  = (l.kcal,l.protein,l.fat,l.carbs)
          )
    """)


def upgrade() -> None:
    op.execute("LOCK TABLE products IN SHARE ROW EXCLUSIVE MODE")
    _rename_usda(reverse=False)
    # Include unmodified rows in the partition to detect existing target identities.
    op.execute("""
        WITH cleaned AS (
            SELECT p.*,
                replace(name, '&quot;', '"') AS title,
                replace(brand, '&quot;', '"') AS maker
            FROM products p
        ), ranked AS (
            SELECT *, count(*) OVER (
                PARTITION BY lower(title), lower(maker), calories, protein, fat, carbs
            ) AS copies FROM cleaned
        )
        UPDATE products p SET name = r.title, brand = r.maker
        FROM ranked r WHERE p.id = r.id AND r.copies = 1
          AND (p.name, p.brand) IS DISTINCT FROM (r.title, r.maker)
          AND EXISTS (SELECT 1 FROM product_sources s
                      WHERE s.product_id = p.id AND s.source = 'open_food_facts')
    """)
    op.create_index(
        "ix_products_search",
        "products",
        [
            sa.text(
                "to_tsvector('simple'::regconfig, regexp_replace(translate("
                "lower(name || ' ' || coalesce(brand, '')), 'ё', 'е'), "
                "'[^[:alnum:]]+', ' ', 'g'))"
            )
        ],
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_products_search", table_name="products")
    _rename_usda(reverse=True)
    # A decoded quote cannot safely be distinguished from a pre-existing quote.

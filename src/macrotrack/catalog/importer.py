"""Plan or apply one validated snapshot in the caller's PostgreSQL transaction."""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import batched, islice
from typing import Literal

from sqlalchemy import Connection, text

from macrotrack.schemas.product import ProductCreate

type CatalogSource = Literal["open_food_facts", "usda_sr_legacy"]


@dataclass(frozen=True)
class ImportResult:
    selected_codes: int
    unchanged: int
    conflicts: int
    new_links: int
    new_products: int


def import_products(
    connection: Connection,
    candidates: Mapping[str, ProductCreate],
    *,
    source: CatalogSource = "open_food_facts",
    apply: bool = False,
    limit: int | None = None,
) -> ImportResult:
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    # No network or dump parsing under lock. Staging is connection-local.
    connection.execute(
        text("""
        CREATE TEMP TABLE catalog_stage (
            code text PRIMARY KEY, name text NOT NULL, brand text,
            calories numeric NOT NULL, protein numeric NOT NULL,
            fat numeric NOT NULL, carbs numeric NOT NULL,
            linked_id integer, matched_id integer
        ) ON COMMIT DROP
    """)
    )
    for batch in batched(islice(candidates.items(), limit), 500):
        connection.execute(
            text("""
                INSERT INTO pg_temp.catalog_stage
                    (code, name, brand, calories, protein, fat, carbs)
                VALUES (:code, :name, :brand, :calories, :protein, :fat, :carbs)
            """),
            [{"code": code, **product.model_dump()} for code, product in batch],
        )
    if apply:
        # Serialize with catalog edits and concurrent imports, allowing reads.
        connection.execute(
            text("LOCK TABLE products, product_sources IN SHARE ROW EXCLUSIVE MODE")
        )
    connection.execute(
        text("""
        UPDATE pg_temp.catalog_stage s SET linked_id = ps.product_id
        FROM product_sources ps
        WHERE ps.source = :source AND ps.external_id = s.code
    """),
        {"source": source},
    )
    match = text("""
        UPDATE pg_temp.catalog_stage s SET matched_id = p.id
        FROM products p
        WHERE s.matched_id IS NULL AND lower(p.name) = lower(s.name)
          AND lower(p.brand) IS NOT DISTINCT FROM lower(s.brand)
          AND (p.calories, p.protein, p.fat, p.carbs) =
              (s.calories, s.protein, s.fat, s.carbs)
    """)
    connection.execute(match)
    summary = connection.execute(
        text("""
        SELECT count(*),
            count(*) FILTER (WHERE linked_id = matched_id),
            count(*) FILTER (WHERE linked_id IS NOT NULL
                              AND linked_id IS DISTINCT FROM matched_id),
            count(*) FILTER (WHERE linked_id IS NULL),
            count(DISTINCT (lower(name), lower(brand), calories, protein, fat, carbs))
                FILTER (WHERE linked_id IS NULL AND matched_id IS NULL)
        FROM pg_temp.catalog_stage
    """)
    ).one()
    result = ImportResult(*summary)
    if apply and result.new_links:
        connection.execute(
            text("""
            INSERT INTO products (name, brand, calories, protein, fat, carbs)
            SELECT DISTINCT ON (lower(name), lower(brand), calories, protein, fat, carbs)
                name, brand, calories, protein, fat, carbs
            FROM pg_temp.catalog_stage WHERE linked_id IS NULL AND matched_id IS NULL
            ORDER BY lower(name), lower(brand), calories, protein, fat, carbs, code
        """)
        )
        connection.execute(match)
        connection.execute(
            text("""
            INSERT INTO product_sources (product_id, source, external_id)
            SELECT matched_id, :source, code
            FROM pg_temp.catalog_stage WHERE linked_id IS NULL
        """),
            {"source": source},
        )
    connection.execute(text("DROP TABLE pg_temp.catalog_stage"))
    return result

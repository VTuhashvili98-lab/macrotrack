import logging
from io import StringIO

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection


def render_sql(revision: str) -> str:
    buffer = StringIO()
    command.upgrade(Config("alembic.ini", output_buffer=buffer), revision, sql=True)
    return buffer.getvalue()


def test_full_offline_upgrade() -> None:
    sql = render_sql("head")
    assert "CREATE TABLE recipes" in sql
    assert "CREATE UNIQUE INDEX uq_products_name_lower" in sql
    assert sql.strip().endswith("COMMIT;")


def test_offline_upgrade_preserves_existing_loggers() -> None:
    logger = logging.getLogger("macrotrack.migration_test")
    assert not logger.disabled
    render_sql("head")
    assert not logger.disabled


def test_offline_normalization(db_connection: Connection) -> None:
    # Run only this revision against an isolated temporary table.
    sql = render_sql("a7d29e4c61b8:b83f2c9d41e6").strip()
    assert sql.startswith("BEGIN;") and sql.endswith("COMMIT;")
    db_connection.exec_driver_sql(
        "CREATE TEMP TABLE products (id integer PRIMARY KEY, name text "
        "CONSTRAINT uq_products_name UNIQUE) ON COMMIT DROP"
    )
    db_connection.exec_driver_sql(
        "INSERT INTO products VALUES (1, '  Brown\t\u00a0rice\u3000')"
    )
    db_connection.exec_driver_sql(sql.removeprefix("BEGIN;").removesuffix("COMMIT;"))
    assert (
        db_connection.exec_driver_sql("SELECT name FROM products").scalar_one()
        == "Brown rice"
    )

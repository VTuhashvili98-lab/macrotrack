from decimal import Decimal

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import IntegrityError


def test_snapshot_upgrade_and_downgrade(db_connection: Connection) -> None:
    # The temporary tables shadow application tables on this connection only.
    execute = db_connection.exec_driver_sql
    execute(
        "CREATE TEMP TABLE products (id int PRIMARY KEY, name text, calories numeric, protein numeric, fat numeric, carbs numeric) ON COMMIT DROP"
    )
    execute(
        "CREATE TEMP TABLE food_entries (product_id int, grams numeric) ON COMMIT DROP"
    )
    execute(
        "INSERT INTO products VALUES (1,'Pear',55.25,0.4,0.1,12.5),(2,'Water',0,0,0,0)"
    )
    execute("INSERT INTO food_entries VALUES (1,250),(2,10),(1,12.5)")
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "d4fc682b9a10"
    )
    assert revision is not None
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.upgrade()
        execute("UPDATE products SET calories=0, name='Changed'")
        rows = execute(
            "SELECT product_name, calories_per_100g, protein_per_100g, fat_per_100g, carbs_per_100g FROM food_entries ORDER BY grams"
        ).all()
        assert rows[0] == ("Water", 0, 0, 0, 0)
        assert (
            rows[1]
            == rows[2]
            == (
                "Pear",
                Decimal("55.25"),
                Decimal("0.4"),
                Decimal("0.1"),
                Decimal("12.5"),
            )
        )
        for change in ("product_name=NULL", "protein_per_100g=NULL", "fat_per_100g=-1"):
            with pytest.raises(IntegrityError), db_connection.begin_nested():
                execute(f"UPDATE food_entries SET {change}")
        revision.module.downgrade()
        assert execute("SELECT * FROM food_entries ORDER BY grams").all() == [
            (2, 10),
            (1, Decimal("12.5")),
            (1, 250),
        ]

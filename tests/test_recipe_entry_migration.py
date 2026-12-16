import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError, IntegrityError


def test_recipe_entry_upgrade_and_downgrade(db_connection: Connection) -> None:
    execute = db_connection.exec_driver_sql
    execute("""
        CREATE TEMP TABLE food_entries (
            product_id integer NOT NULL, product_name varchar(200) NOT NULL,
            calories_per_100g numeric(8,2) NOT NULL, protein_per_100g numeric(8,2) NOT NULL,
            fat_per_100g numeric(8,2) NOT NULL, carbs_per_100g numeric(8,2) NOT NULL,
            CONSTRAINT ck_food_entries_snapshot CHECK (calories_per_100g >= 0)
        ) ON COMMIT DROP
    """)
    execute("INSERT INTO food_entries VALUES (1, 'Old product', 100, 5, 4, 3)")
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "f2a1e7c803bd"
    )
    assert revision is not None
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.upgrade()
        assert execute(
            "SELECT product_name, calories_per_100g, recipe_id FROM food_entries"
        ).one() == ("Old product", 100, None)
        for fields in (
            "NULL, NULL, 1, NULL",
            "1, 'Product', 1, 'Recipe'",
            "NULL, NULL, NULL, NULL",
        ):
            with pytest.raises(IntegrityError), db_connection.begin_nested():
                execute(
                    "INSERT INTO food_entries (product_id, product_name, recipe_id, recipe_name, calories_per_100g, protein_per_100g, fat_per_100g, carbs_per_100g) VALUES ("
                    + fields
                    + ", 100, 1, 1, 1)"
                )
        execute("""
            INSERT INTO food_entries (recipe_id, recipe_name, calories_per_100g, protein_per_100g, fat_per_100g, carbs_per_100g)
            VALUES (2, 'Recipe', 1000000, 1, 1, 1)
        """)
        with (
            pytest.raises(DBAPIError, match="Cannot downgrade"),
            db_connection.begin_nested(),
        ):
            revision.module.downgrade()
        execute("DELETE FROM food_entries WHERE recipe_id IS NOT NULL")
        revision.module.downgrade()
        assert execute(
            "SELECT product_id, product_name, calories_per_100g FROM food_entries"
        ).one() == (1, "Old product", 100)

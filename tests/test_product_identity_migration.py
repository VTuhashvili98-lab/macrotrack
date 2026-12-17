import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import IntegrityError


def test_product_identity_migration(db_connection: Connection) -> None:
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "c47d5b26af31"
    )
    assert revision is not None
    execute = db_connection.exec_driver_sql
    insert = (
        "INSERT INTO products (name, brand, calories, protein, fat, carbs) "
        "VALUES (%s, %s, 60, 3, 3, 5) RETURNING id"
    )
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.downgrade()
        milk = execute(insert, ("Milk", "  Local\t\u00a0Farm  ")).scalar_one()
        tea = execute(insert, ("Tea", "\u3000")).scalar_one()
        with pytest.raises(IntegrityError), db_connection.begin_nested():
            execute(insert, ("MILK", "Another"))
        revision.module.upgrade()
        assert (
            execute("SELECT brand FROM products WHERE id = %s", (milk,)).scalar_one()
            == "Local Farm"
        )
        assert (
            execute("SELECT brand FROM products WHERE id = %s", (tea,)).scalar_one()
            is None
        )
        for duplicate in [("MILK", "local farm"), ("tea", None)]:
            with pytest.raises(IntegrityError), db_connection.begin_nested():
                execute(insert, duplicate)
        other = execute(insert, ("MILK", "Another")).scalar_one()
        with pytest.raises(IntegrityError), db_connection.begin_nested():
            revision.module.downgrade()
        assert execute(
            "SELECT id FROM products WHERE lower(name) = 'milk' ORDER BY id"
        ).scalars().all() == [milk, other]
        with pytest.raises(IntegrityError), db_connection.begin_nested():
            execute(insert, ("Milk", "ANOTHER"))

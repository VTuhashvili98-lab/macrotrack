from datetime import datetime, timezone

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError


def test_goal_history_migration_preserves_current_goal(
    db_connection: Connection,
) -> None:
    execute = db_connection.exec_driver_sql
    owner = execute(
        "INSERT INTO users (username, password_hash) VALUES ('migration_goal', 'unused') RETURNING id"
    ).scalar_one()
    timestamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    execute(
        "INSERT INTO nutrition_goals (user_id, calories, protein, fat, carbs, created_at, updated_at) "
        "VALUES (%s, 1000, 100, 10, 200, %s, %s)",
        (owner, timestamp, timestamp),
    )
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "e6b7c12a04f9"
    )
    assert revision is not None
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.downgrade()
        revision.module.upgrade()
        row = execute(
            "SELECT calories, updated_at FROM nutrition_goals WHERE user_id = %s",
            (owner,),
        ).one()
        assert row == (1000, timestamp)
        execute(
            "INSERT INTO nutrition_goal_history (user_id, valid_from, valid_until, calories, protein, fat, carbs) "
            "VALUES (%s, '2025-12-01T00:00:00Z', %s, 900, 90, 9, 190)",
            (owner, timestamp),
        )
        with (
            pytest.raises(DBAPIError, match="Cannot downgrade"),
            db_connection.begin_nested(),
        ):
            revision.module.downgrade()
        assert (
            execute(
                "SELECT count(*) FROM nutrition_goal_history WHERE user_id = %s",
                (owner,),
            ).scalar_one()
            == 1
        )

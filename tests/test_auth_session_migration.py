from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Connection


def test_auth_session_migration_invalidates_legacy_tokens(
    db_connection: Connection,
) -> None:
    execute = db_connection.exec_driver_sql
    owner = execute(
        "INSERT INTO users (username, password_hash) VALUES ('migration_session', 'unused') RETURNING id"
    ).scalar_one()
    revision = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "a32f9d04c8b1"
    )
    assert revision is not None
    with Operations.context(MigrationContext.configure(db_connection)):
        revision.module.downgrade()
        token_id = execute(
            "INSERT INTO refresh_tokens (user_id, token_hash, created_at, expires_at) "
            "VALUES (%s, %s, now(), now() + interval '30 days') RETURNING id",
            (owner, "a" * 64),
        ).scalar_one()
        revision.module.upgrade()
        row = execute(
            "SELECT r.session_id, r.revoked_at IS NOT NULL, s.revoked_at IS NOT NULL "
            "FROM refresh_tokens r JOIN auth_sessions s ON r.session_id = s.id "
            "WHERE r.id = %s",
            (token_id,),
        ).one()
        assert row == (token_id, True, True)
        new_id = execute(
            "INSERT INTO auth_sessions (user_id, created_at, expires_at) "
            "VALUES (%s, now(), now() + interval '90 days') RETURNING id",
            (owner,),
        ).scalar_one()
        assert new_id > token_id
        revision.module.downgrade()
        assert execute(
            "SELECT revoked_at IS NOT NULL FROM refresh_tokens WHERE id = %s",
            (token_id,),
        ).scalar_one()
        revision.module.upgrade()

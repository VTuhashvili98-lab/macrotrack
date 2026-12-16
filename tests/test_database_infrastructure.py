from secrets import token_hex

from sqlalchemy import Connection, Engine, delete, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.config import TEST_DATABASE_NAME
from macrotrack.database import SessionFactory
from macrotrack.models.user import User


def test_session_factories_use_application_settings(
    test_engine: Engine,
    db_connection: Connection,
    db_session: Session,
    independent_session_factory: sessionmaker[Session],
) -> None:
    with (
        SessionFactory() as application_session,
        independent_session_factory() as worker,
    ):
        assert test_engine.url.database == TEST_DATABASE_NAME
        assert db_connection.engine is test_engine
        assert db_session.get_bind() is db_connection
        assert worker.get_bind() is test_engine
        assert db_session.join_transaction_mode == "create_savepoint"
        assert worker.join_transaction_mode == application_session.join_transaction_mode
        assert db_session.expire_on_commit is False
        assert worker.expire_on_commit is application_session.expire_on_commit is False


def test_isolated_session_commit_and_rollback_preserve_outer_transaction(
    db_connection: Connection,
    db_session: Session,
    db_session_factory: sessionmaker[Session],
    independent_session_factory: sessionmaker[Session],
) -> None:
    username = f"fixture_{token_hex(8)}"
    user = User(username=username, password_hash="unused")
    db_session.add(user)
    db_session.commit()
    assert not inspect(user).expired
    user_id = user.id

    assert db_connection.in_transaction()

    # A new session on the same connection can see the committed SAVEPOINT.
    with db_session_factory() as reader:
        assert reader is not db_session
        assert reader.get(User, user_id) is not None

    # The row is still invisible outside the test's outer transaction.
    with independent_session_factory() as outside:
        assert outside.get(User, user_id) is None

    user.username = f"changed_{token_hex(8)}"
    db_session.flush()
    db_session.rollback()

    assert db_connection.in_transaction()
    with db_session_factory() as reader:
        restored = reader.get(User, user_id)
        assert restored is not None
        assert restored.username == username


def test_independent_sessions_have_separate_connections_and_real_commits(
    independent_session_factory: sessionmaker[Session],
) -> None:
    username = f"worker_{token_hex(8)}"
    try:
        with (
            independent_session_factory() as writer,
            independent_session_factory() as reader,
        ):
            user = User(username=username, password_hash="unused")
            writer.add(user)
            writer.flush()
            user_id = user.id

            writer_pid = writer.scalar(text("SELECT pg_backend_pid()"))
            reader_pid = reader.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(writer_pid, int)
            assert isinstance(reader_pid, int)
            assert writer_pid != reader_pid
            assert reader.get(User, user_id) is None

            writer.commit()
            # End the reader's previous transaction before checking visibility.
            reader.rollback()
            assert reader.get(User, user_id) is not None
    finally:
        with independent_session_factory() as cleanup:
            cleanup.execute(delete(User).where(User.username == username))
            cleanup.commit()

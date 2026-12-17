from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.config import TEST_DATABASE_NAME, get_auth_settings
from macrotrack.database import create_session_factory, engine, get_session
from macrotrack.main import app


@pytest.fixture(autouse=True)
def auth_test_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Use deterministic auth defaults regardless of local deployment settings.
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15")
    monkeypatch.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "30")
    monkeypatch.setenv("AUTH_SESSION_EXPIRE_DAYS", "90")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "true")
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "5")
    monkeypatch.setenv("LOGIN_RATE_WINDOW_SECONDS", "60")
    monkeypatch.setenv("REGISTRATION_RATE_LIMIT", "5")
    monkeypatch.setenv("REGISTRATION_RATE_WINDOW_SECONDS", "60")
    monkeypatch.setenv("REFRESH_RATE_LIMIT", "30")
    monkeypatch.setenv("REFRESH_RATE_WINDOW_SECONDS", "60")
    get_auth_settings.cache_clear()
    try:
        yield
    finally:
        get_auth_settings.cache_clear()


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    engine_for_tests = create_engine(engine.url.set(database=TEST_DATABASE_NAME))
    try:
        yield engine_for_tests
    finally:
        engine_for_tests.dispose()


@pytest.fixture(scope="session")
def independent_session_factory(test_engine: Engine) -> sessionmaker[Session]:
    # Each call gets a new session and its own transaction.
    return create_session_factory(test_engine)


@pytest.fixture
def db_connection(test_engine: Engine) -> Iterator[Connection]:
    with test_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            if not transaction.is_active:
                pytest.fail("The test's outer database transaction ended unexpectedly")
            transaction.rollback()


@pytest.fixture
def db_session_factory(db_connection: Connection) -> sessionmaker[Session]:
    # Commits release a SAVEPOINT, not the test's outer transaction.
    factory = create_session_factory(db_connection)
    factory.configure(join_transaction_mode="create_savepoint")
    return factory


@pytest.fixture
def db_session(db_session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with db_session_factory() as session:
        yield session


@pytest.fixture
def client(
    db_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    # Keep unrelated API tests independent of the shared rate-limit state.
    monkeypatch.setattr("macrotrack.auth.increment_counter", lambda key, seconds: 1)

    def get_test_session() -> Iterator[Session]:
        with db_session_factory() as session:
            yield session

    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_session, get_test_session)
        with TestClient(app, base_url="https://testserver") as test_client:
            yield test_client

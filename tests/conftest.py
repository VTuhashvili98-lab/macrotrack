from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine
from sqlalchemy.orm import Session

from macrotrack.config import TEST_DATABASE_NAME, get_auth_settings
from macrotrack.database import engine, get_session
from macrotrack.main import app

test_engine = create_engine(engine.url.set(database=TEST_DATABASE_NAME))


@pytest.fixture(autouse=True)
def auth_test_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Use deterministic auth defaults regardless of local deployment settings.
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "15")
    monkeypatch.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "30")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "true")
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "5")
    monkeypatch.setenv("LOGIN_RATE_WINDOW_SECONDS", "60")
    get_auth_settings.cache_clear()
    try:
        yield
    finally:
        get_auth_settings.cache_clear()


@pytest.fixture
def db_connection() -> Iterator[Connection]:
    with test_engine.connect() as connection:
        transaction = connection.begin()

        try:
            yield connection
        finally:
            transaction.rollback()


@pytest.fixture
def db_session(db_connection: Connection) -> Iterator[Session]:
    with Session(
        bind=db_connection,
        join_transaction_mode="create_savepoint",
    ) as session:
        yield session


@pytest.fixture
def client(
    db_connection: Connection,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    # Keep unrelated API tests independent of the shared rate-limit state.
    monkeypatch.setattr("macrotrack.auth.increment_counter", lambda key, seconds: 1)

    def get_test_session() -> Iterator[Session]:
        with Session(
            bind=db_connection,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session

    app.dependency_overrides[get_session] = get_test_session

    try:
        with TestClient(app, base_url="https://testserver") as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_session, None)

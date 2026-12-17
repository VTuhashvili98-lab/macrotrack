from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Final

from fastapi import Depends
from sqlalchemy import URL, Connection, Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.config import get_database_settings

settings = get_database_settings()

database_url = URL.create(
    drivername="postgresql+psycopg",
    username=settings.postgres_user,
    password=settings.postgres_password.get_secret_value(),
    host=settings.postgres_host,
    port=settings.postgres_port,
    database=settings.postgres_db,
    query={"options": "-c timezone=UTC"},  # Return consistent timestamptz values.
)

# Preserve the former 5 + 10 maximum per worker. Reuse all connections
# lazily opened under sustained load instead of reconnecting on each burst.
SESSION_CAPACITY: Final = 15
engine = create_engine(database_url, pool_size=SESSION_CAPACITY, max_overflow=0)


def create_session_factory(bind: Engine | Connection) -> sessionmaker[Session]:
    return sessionmaker(bind=bind, expire_on_commit=False)


SessionFactory = create_session_factory(engine)


def get_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


# Share one admission queue across authentication and all handlers. Excess
# requests wait asynchronously, leaving threads free to validate responses
# and finish sessions. Return the connection before sending the response.
DatabaseSession = Annotated[
    Session, Depends(get_session, scope="function", max_concurrency=SESSION_CAPACITY)
]


@contextmanager
def write_transaction(session: Session) -> Iterator[None]:
    """Finish one write, including a transaction autobegun by an earlier read."""
    try:
        yield
        session.commit()
    except Exception:
        session.rollback()
        raise

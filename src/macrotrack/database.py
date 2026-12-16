from collections.abc import Iterator
from contextlib import contextmanager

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

engine = create_engine(database_url)


def create_session_factory(bind: Engine | Connection) -> sessionmaker[Session]:
    return sessionmaker(bind=bind, expire_on_commit=False)


SessionFactory = create_session_factory(engine)


def get_session() -> Iterator[Session]:
    with SessionFactory() as session:
        yield session


@contextmanager
def write_transaction(session: Session) -> Iterator[None]:
    """Finish one write, including a transaction autobegun by an earlier read."""
    try:
        yield
        session.commit()
    except Exception:
        session.rollback()
        raise

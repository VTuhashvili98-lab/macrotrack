from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from macrotrack.models.token import RefreshToken
from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate
from macrotrack.services.tokens import issue_refresh_token
from macrotrack.services.users import register_user
from macrotrack.tokens import hash_refresh_token


@pytest.fixture
def registered_user(db_session: Session) -> User:
    user_data = UserCreate(
        username="Valeriy",
        password="12345678",
    )

    return register_user(
        session=db_session,
        user_data=user_data,
    )


def test_issue_refresh_token(db_session: Session, registered_user: User) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    token_hash = hash_refresh_token(token)

    db_session.flush()

    refresh_token = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    )

    assert refresh_token is not None
    assert refresh_token.user_id == registered_user.id
    assert refresh_token.token_hash == token_hash


def test_refresh_token_expiration(
    db_session: Session,
    registered_user: User,
) -> None:
    before = datetime.now(timezone.utc)

    token = issue_refresh_token(db_session, registered_user.id)

    after = datetime.now(timezone.utc)

    db_session.flush()

    refresh_token = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )

    assert refresh_token is not None
    assert before <= refresh_token.created_at <= after
    assert refresh_token.expires_at - refresh_token.created_at == timedelta(days=30)


def test_refresh_token_not_revoked(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)

    db_session.flush()

    refresh_token = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )

    assert refresh_token is not None
    assert refresh_token.revoked_at is None


def test_issue_refresh_token_without_commit(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)

    db_session.flush()

    stmt = select(RefreshToken).where(
        RefreshToken.token_hash == hash_refresh_token(token)
    )

    refresh_token = db_session.scalar(stmt)

    assert refresh_token is not None

    db_session.rollback()

    new_refresh_token = db_session.scalar(stmt)

    assert new_refresh_token is None

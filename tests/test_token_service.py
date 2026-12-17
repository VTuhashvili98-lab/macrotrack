from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.token import AuthSession, RefreshToken
from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate
from macrotrack.services.tokens import (
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
)
from macrotrack.services.users import register_user
from macrotrack.tokens import generate_refresh_token, hash_refresh_token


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


def test_configured_refresh_token_expiration(
    db_session: Session,
    registered_user: User,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "2")
    get_auth_settings.cache_clear()
    token = issue_refresh_token(db_session, registered_user.id)
    db_session.flush()

    record = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )
    assert record is not None
    assert record.expires_at - record.created_at == timedelta(days=2)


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


def test_revoke_refresh_token(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    before = datetime.now(timezone.utc)

    revoke_refresh_token(db_session, token)

    after = datetime.now(timezone.utc)
    db_session.flush()

    record = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )
    assert record is not None
    assert record.revoked_at is not None
    assert before <= record.revoked_at <= after


def test_revoke_already_revoked_token(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    record = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )
    assert record is not None
    revoked_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    record.revoked_at = revoked_at
    db_session.flush()

    revoke_refresh_token(db_session, token)
    db_session.flush()
    db_session.refresh(record)

    assert record.revoked_at == revoked_at


def test_revoke_expired_refresh_token(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    record = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )
    assert record is not None
    record.created_at = datetime.now(timezone.utc) - timedelta(days=31)
    record.expires_at = record.created_at + timedelta(days=30)
    db_session.flush()

    revoke_refresh_token(db_session, token)
    db_session.flush()
    db_session.refresh(record)

    assert record.revoked_at is None


def test_revoke_unknown_refresh_token(db_session: Session) -> None:
    token = generate_refresh_token()
    stmt = select(RefreshToken).where(
        RefreshToken.token_hash == hash_refresh_token(token)
    )

    assert db_session.scalar(stmt) is None

    revoke_refresh_token(db_session, token)
    db_session.flush()

    assert db_session.scalar(stmt) is None


def test_revoke_refresh_token_without_commit(
    db_session: Session,
    registered_user: User,
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    db_session.commit()
    stmt = select(RefreshToken).where(
        RefreshToken.token_hash == hash_refresh_token(token)
    )

    revoke_refresh_token(db_session, token)
    db_session.flush()

    record = db_session.scalar(stmt)
    assert record is not None
    assert record.revoked_at is not None

    db_session.rollback()

    record = db_session.scalar(stmt)
    assert record is not None
    assert record.revoked_at is None


def test_replay_revokes_only_its_family(
    db_session: Session, registered_user: User
) -> None:
    first = issue_refresh_token(db_session, registered_user.id)
    other = issue_refresh_token(db_session, registered_user.id)
    rotated = rotate_refresh_token(db_session, first)
    assert rotated is not None
    latest = rotate_refresh_token(db_session, rotated.refresh_token)
    assert latest is not None
    old = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(first))
    )
    assert old is not None
    family = db_session.get(AuthSession, old.session_id)
    assert family is not None
    assert family.expires_at - family.created_at == timedelta(days=90)
    # Replay evidence survives the token's own expiration.
    old.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert rotate_refresh_token(db_session, first) is None
    assert family.revoked_at is not None
    assert rotate_refresh_token(db_session, latest.refresh_token) is None
    assert rotate_refresh_token(db_session, other) is not None


def test_configured_absolute_session_expiry(
    db_session: Session, registered_user: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUTH_SESSION_EXPIRE_DAYS", "1")
    get_auth_settings.cache_clear()
    token = issue_refresh_token(db_session, registered_user.id)
    record = db_session.scalar(
        select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(token))
    )
    assert record is not None
    family = db_session.get(AuthSession, record.session_id)
    assert family is not None
    assert family.expires_at - family.created_at == timedelta(days=1)
    assert record.expires_at == family.expires_at


def test_logout_with_rotated_token_revokes_successor(
    db_session: Session, registered_user: User
) -> None:
    token = issue_refresh_token(db_session, registered_user.id)
    rotated = rotate_refresh_token(db_session, token)
    assert rotated is not None
    revoke_refresh_token(db_session, token)
    assert rotate_refresh_token(db_session, rotated.refresh_token) is None

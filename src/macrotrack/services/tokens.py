from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.token import AuthSession, RefreshToken
from macrotrack.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)


@dataclass(frozen=True)
class SessionTokens:
    access_token: str
    refresh_token: str
    refresh_expires_at: datetime


def _issue_token(
    session: Session, family: AuthSession, now: datetime
) -> tuple[str, datetime]:
    token = generate_refresh_token()
    expires_at = min(
        now + timedelta(days=get_auth_settings().refresh_token_expire_days),
        family.expires_at,
    )
    session.add(
        RefreshToken(
            user_id=family.user_id,
            session_id=family.id,
            token_hash=hash_refresh_token(token),
            created_at=now,
            expires_at=expires_at,
        )
    )
    return token, expires_at


def start_auth_session(session: Session, user_id: int) -> SessionTokens:
    now = datetime.now(timezone.utc)
    family = AuthSession(
        user_id=user_id,
        created_at=now,
        expires_at=now + timedelta(days=get_auth_settings().auth_session_expire_days),
    )
    session.add(family)
    session.flush()
    token, expires_at = _issue_token(session, family, now)
    return SessionTokens(
        create_access_token(user_id, session_expires_at=family.expires_at),
        token,
        expires_at,
    )


def issue_refresh_token(session: Session, user_id: int) -> str:
    return start_auth_session(session, user_id).refresh_token


def _lock_family_and_token(
    session: Session, token: str
) -> tuple[AuthSession, RefreshToken] | None:
    token_hash = hash_refresh_token(token)
    family_id = session.scalar(
        select(RefreshToken.session_id).where(RefreshToken.token_hash == token_hash)
    )
    if family_id is None:
        return None

    # Refresh and logout acquire the same family lock before token rows.
    # The caller holds it until commit or rollback, including successor issuance.
    family = session.scalar(
        select(AuthSession)
        .where(AuthSession.id == family_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if family is None:
        return None
    record = session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == token_hash)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if record is None:
        return None
    return family, record


def _revoke_family(session: Session, family: AuthSession, now: datetime) -> None:
    if family.revoked_at is not None:
        return
    family.revoked_at = now
    session.execute(
        update(RefreshToken)
        .where(RefreshToken.session_id == family.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def rotate_refresh_token(session: Session, token: str) -> SessionTokens | None:
    locked = _lock_family_and_token(session, token)
    if locked is None:
        return None
    family, old_token = locked
    now = datetime.now(timezone.utc)
    if family.revoked_at is not None or family.expires_at <= now:
        return None
    # A used token remains replay evidence even after its own expiry.
    if old_token.revoked_at is not None:
        _revoke_family(session, family, now)
        return None
    if old_token.expires_at <= now:
        return None
    old_token.revoked_at = now
    new_token, expires_at = _issue_token(session, family, now)
    return SessionTokens(
        create_access_token(family.user_id, session_expires_at=family.expires_at),
        new_token,
        expires_at,
    )


def revoke_refresh_token(session: Session, token: str) -> None:
    locked = _lock_family_and_token(session, token)
    if locked is None:
        return
    family, record = locked
    now = datetime.now(timezone.utc)
    # Logout can arrive with the old cookie after a concurrent rotation.
    # Revoking the family must still invalidate the already-issued successor.
    if record.revoked_at is not None or record.expires_at > now:
        _revoke_family(session, family, now)

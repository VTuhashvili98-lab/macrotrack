from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from macrotrack.config import get_auth_settings
from macrotrack.models.token import RefreshToken
from macrotrack.tokens import (
    create_access_token,
    generate_refresh_token,
    hash_refresh_token,
)


def issue_refresh_token(
    session: Session,
    user_id: int,
) -> str:
    token = generate_refresh_token()
    token_hash = hash_refresh_token(token)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(days=get_auth_settings().refresh_token_expire_days)

    refresh_token = RefreshToken(
        user_id=user_id,
        token_hash=token_hash,
        created_at=now,
        expires_at=expires_at,
    )

    session.add(refresh_token)

    return token


def get_refresh_token_for_update(
    session: Session,
    token: str,
) -> RefreshToken | None:
    return session.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh_token(token))
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def is_refresh_token_valid(refresh_token: RefreshToken) -> bool:
    return refresh_token.revoked_at is None and refresh_token.expires_at > datetime.now(
        timezone.utc
    )


def rotate_refresh_token(
    session: Session,
    token: str,
) -> tuple[str, str] | None:
    old_token = get_refresh_token_for_update(session, token)

    if old_token is None or not is_refresh_token_valid(old_token):
        return None

    old_token.revoked_at = datetime.now(timezone.utc)

    new_access_token = create_access_token(old_token.user_id)
    new_refresh_token = issue_refresh_token(session, old_token.user_id)

    return new_access_token, new_refresh_token


def revoke_refresh_token(
    session: Session,
    token: str,
) -> None:
    refresh_token = get_refresh_token_for_update(session, token)

    if refresh_token is None or not is_refresh_token_valid(refresh_token):
        return

    refresh_token.revoked_at = datetime.now(timezone.utc)

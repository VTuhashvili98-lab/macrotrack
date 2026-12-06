from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from macrotrack.models.token import RefreshToken
from macrotrack.tokens import (
    REFRESH_TOKEN_EXPIRE_DAYS,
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
    expires_at = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

    refresh_token = RefreshToken(
        user_id=user_id,
        token_hash=token_hash,
        created_at=now,
        expires_at=expires_at,
    )

    session.add(refresh_token)

    return token

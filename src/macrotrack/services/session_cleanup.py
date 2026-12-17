from datetime import datetime, timezone

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from macrotrack.models.token import AuthSession


def delete_finished_sessions(
    session: Session, *, cutoff: datetime, batch_size: int
) -> int:
    """Delete one batch of terminal families; the caller owns the transaction."""
    if (
        cutoff.utcoffset() is None
        or cutoff > datetime.now(timezone.utc)
        or not 1 <= batch_size <= 10_000
    ):
        raise ValueError("Expected a past aware cutoff and a batch size of 1–10000")

    # Never delete individual expired/consumed tokens from active families:
    # they are replay evidence. Lock the parent rows in the same order as
    # rotation/logout and skip busy families, leaving them for another run.
    candidates = (
        select(AuthSession.id)
        .where(or_(AuthSession.expires_at <= cutoff, AuthSession.revoked_at <= cutoff))
        .order_by(AuthSession.id)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
        .cte("finished_sessions")
    )
    deleted = session.scalars(
        delete(AuthSession)
        .where(AuthSession.id.in_(select(candidates.c.id)))
        .returning(AuthSession.id)
        .execution_options(synchronize_session=False)
    ).all()
    # PostgreSQL cascades the deletion to refresh_tokens; no user data is removed.
    return len(deleted)

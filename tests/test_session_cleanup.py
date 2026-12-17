from datetime import datetime, timedelta, timezone
from secrets import token_hex

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from macrotrack import session_cleanup
from macrotrack.config import CleanupSettings
from macrotrack.models.token import AuthSession, RefreshToken
from macrotrack.models.user import User
from macrotrack.services.session_cleanup import delete_finished_sessions
from macrotrack.services.tokens import rotate_refresh_token
from macrotrack.tokens import generate_refresh_token, hash_refresh_token


@pytest.fixture(autouse=True)
def cleanup_test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_SESSION_RETENTION_DAYS", "7")
    monkeypatch.setenv("AUTH_CLEANUP_BATCH_SIZE", "1000")
    monkeypatch.setenv("AUTH_CLEANUP_INTERVAL_SECONDS", "3600")


def make_user(session: Session) -> int:
    user = User(username=f"cleanup_{token_hex(8)}", password_hash="unused")
    session.add(user)
    session.flush()
    return user.id


def make_family(
    session: Session,
    user_id: int,
    now: datetime,
    *,
    expires_at: datetime,
    revoked_at: datetime | None = None,
) -> tuple[int, str, str]:
    created = now - timedelta(days=100)
    family = AuthSession(
        user_id=user_id,
        created_at=created,
        expires_at=expires_at,
        revoked_at=revoked_at,
    )
    session.add(family)
    session.flush()
    old, current = generate_refresh_token(), generate_refresh_token()
    session.add_all(
        [
            RefreshToken(
                user_id=user_id,
                session_id=family.id,
                token_hash=hash_refresh_token(old),
                created_at=created,
                expires_at=min(expires_at, now - timedelta(days=10)),
                revoked_at=created + timedelta(days=1),
            ),
            RefreshToken(
                user_id=user_id,
                session_id=family.id,
                token_hash=hash_refresh_token(current),
                created_at=created + timedelta(days=1),
                expires_at=min(expires_at, now + timedelta(days=1)),
                revoked_at=revoked_at,
            ),
        ]
    )
    session.flush()
    return family.id, old, current


def family_ids(session: Session, user_id: int) -> set[int]:
    return set(
        session.scalars(select(AuthSession.id).where(AuthSession.user_id == user_id))
    )


def test_cleanup_only_removes_terminal_families_past_retention(
    db_session: Session,
) -> None:
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=7)
    user_id = make_user(db_session)
    expired, expired_old, expired_current = make_family(
        db_session, user_id, now, expires_at=cutoff
    )
    revoked, revoked_old, revoked_current = make_family(
        db_session,
        user_id,
        now,
        expires_at=now + timedelta(days=30),
        revoked_at=cutoff,
    )
    recent_expired, _, _ = make_family(
        db_session, user_id, now, expires_at=cutoff + timedelta(microseconds=1)
    )
    recent_revoked, _, _ = make_family(
        db_session,
        user_id,
        now,
        expires_at=now + timedelta(days=30),
        revoked_at=cutoff + timedelta(microseconds=1),
    )
    active, old, current = make_family(
        db_session, user_id, now, expires_at=now + timedelta(days=30)
    )
    idle, _, idle_current = make_family(
        db_session, user_id, now, expires_at=now + timedelta(days=30)
    )
    idle_record = db_session.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == hash_refresh_token(idle_current)
        )
    )
    assert idle_record is not None
    idle_record.expires_at = now - timedelta(days=30)
    db_session.commit()

    assert delete_finished_sessions(db_session, cutoff=cutoff, batch_size=100) == 2
    db_session.commit()
    assert family_ids(db_session, user_id) == {
        recent_expired,
        recent_revoked,
        active,
        idle,
    }
    assert db_session.get(User, user_id) is not None

    records = db_session.execute(
        select(RefreshToken.session_id, RefreshToken.token_hash).where(
            RefreshToken.user_id == user_id
        )
    ).all()
    assert len(records) == 8
    hashes = {row.token_hash for row in records}
    assert hash_refresh_token(old) in hashes
    assert hash_refresh_token(current) in hashes
    assert hash_refresh_token(idle_current) in hashes
    assert not any(row.session_id in {expired, revoked} for row in records)
    for token in (expired_old, expired_current, revoked_old, revoked_current):
        assert rotate_refresh_token(db_session, token) is None
    # Even an individually expired and consumed token must still trigger
    # family revocation while the absolute session lifetime has not ended.
    assert rotate_refresh_token(db_session, old) is None
    assert rotate_refresh_token(db_session, current) is None
    active_family = db_session.get(AuthSession, active)
    assert active_family is not None and active_family.revoked_at is not None


def test_cleanup_is_bounded_and_does_not_commit(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    user_id = make_user(db_session)
    finished = {
        make_family(db_session, user_id, now, expires_at=now - timedelta(days=8))[0]
        for _ in range(3)
    }
    db_session.commit()
    assert delete_finished_sessions(db_session, cutoff=now, batch_size=2) == 2
    assert len(family_ids(db_session, user_id)) == 1
    db_session.rollback()
    assert family_ids(db_session, user_id) == finished


def test_cleanup_drains_batches_and_is_idempotent(
    db_session_factory: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    with db_session_factory() as session:
        user_id = make_user(session)
        for _ in range(5):
            make_family(session, user_id, now, expires_at=now - timedelta(days=8))
        active, _, _ = make_family(
            session, user_id, now, expires_at=now + timedelta(days=90)
        )
        session.commit()

    settings = CleanupSettings(auth_cleanup_batch_size=2, auth_session_retention_days=7)
    assert session_cleanup.run_cleanup(db_session_factory, settings) == 5
    assert session_cleanup.run_cleanup(db_session_factory, settings) == 0
    with db_session_factory() as session:
        assert family_ids(session, user_id) == {active}


def test_cleanup_skips_locked_families(
    independent_session_factory: sessionmaker[Session],
) -> None:
    now = datetime.now(timezone.utc)
    user_id = None
    try:
        with independent_session_factory() as session:
            user_id = make_user(session)
            busy, _, _ = make_family(
                session, user_id, now, expires_at=now - timedelta(days=8)
            )
            free, _, _ = make_family(
                session, user_id, now, expires_at=now - timedelta(days=8)
            )
            session.commit()
        with independent_session_factory() as gate:
            assert (
                gate.scalar(
                    select(AuthSession.id)
                    .where(AuthSession.id == busy)
                    .with_for_update()
                )
                == busy
            )
            with independent_session_factory() as worker:
                worker.execute(text("SET LOCAL lock_timeout = '2s'"))
                worker.execute(text("SET LOCAL statement_timeout = '5s'"))
                assert delete_finished_sessions(worker, cutoff=now, batch_size=100) == 1
                assert family_ids(worker, user_id) == {busy}
                # Roll back this independent integration-test operation;
                # only the fixture user's data is committed/deleted below.
                worker.rollback()
            gate.commit()
        with independent_session_factory() as worker:
            assert delete_finished_sessions(worker, cutoff=now, batch_size=100) == 2
            assert not family_ids(worker, user_id)
            assert (
                worker.scalar(select(AuthSession.id).where(AuthSession.id == free))
                is None
            )
    finally:
        if user_id is not None:
            with independent_session_factory() as session:
                session.execute(delete(User).where(User.id == user_id))
                session.commit()


@pytest.mark.parametrize("batch_size", [0, -1, 10_001])
def test_cleanup_rejects_invalid_batch_size(
    db_session: Session, batch_size: int
) -> None:
    with pytest.raises(ValueError):
        delete_finished_sessions(
            db_session, cutoff=datetime.now(timezone.utc), batch_size=batch_size
        )


@pytest.mark.parametrize("aware", [True, False])
def test_cleanup_rejects_future_or_naive_cutoff(
    db_session: Session, aware: bool
) -> None:
    future = datetime.now(timezone.utc) + timedelta(days=1)
    cutoff = future if aware else future.replace(tzinfo=None)
    with pytest.raises(ValueError):
        delete_finished_sessions(db_session, cutoff=cutoff, batch_size=1)


def test_cleanup_cli_one_shot(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = 0

    def run(_: sessionmaker[Session], settings: CleanupSettings) -> int:
        nonlocal calls
        calls += 1
        assert settings.auth_session_retention_days == 7
        return 3

    monkeypatch.setenv("AUTH_SESSION_RETENTION_DAYS", "7")
    monkeypatch.setattr(session_cleanup, "run_cleanup", run)
    with caplog.at_level("INFO"):
        assert session_cleanup.main([]) == 0
    assert calls == 1
    assert "Deleted 3 finished authentication sessions" in caplog.text


def test_cleanup_cli_failure_and_periodic_retry(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    calls = 0
    intervals: list[float] = []

    def run(_: sessionmaker[Session], settings: CleanupSettings) -> int:
        nonlocal calls
        calls += 1
        if calls <= 2:
            raise SQLAlchemyError("sensitive database detail")
        return 0

    def pause(seconds: float) -> None:
        intervals.append(seconds)
        if len(intervals) == 2:
            raise KeyboardInterrupt

    monkeypatch.setenv("AUTH_CLEANUP_INTERVAL_SECONDS", "60")
    monkeypatch.setattr(session_cleanup, "run_cleanup", run)
    monkeypatch.setattr(session_cleanup, "sleep", pause)
    assert session_cleanup.main([]) == 1
    assert session_cleanup.main(["--watch"]) == 130
    assert calls == 3
    assert intervals == [60, 60]
    assert "Auth session cleanup failed: SQLAlchemyError" in caplog.text
    assert "sensitive database detail" not in caplog.text

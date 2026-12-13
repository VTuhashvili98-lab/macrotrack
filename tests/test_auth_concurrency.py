from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from secrets import token_hex
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, delete, select, text
from sqlalchemy.orm import Session

from macrotrack.database import engine, get_session
from macrotrack.main import app
from macrotrack.models.token import RefreshToken
from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate
from macrotrack.services.tokens import issue_refresh_token, revoke_refresh_token
from macrotrack.services.users import register_user
from macrotrack.tokens import decode_access_token, hash_refresh_token

CSRF_HEADERS = {"X-CSRF-Protection": "1"}


@pytest.fixture
def concurrent_db() -> Iterator[tuple[Engine, int, str]]:
    # Committed data is needed because separate connections cannot see
    # the uncommitted outer transaction of the ordinary test fixture.
    test_engine = create_engine(engine.url.set(database="macrotrack_test"))
    user_id = None
    try:
        with Session(test_engine) as session:
            user = register_user(
                session,
                UserCreate(username=f"race_{token_hex(8)}", password="12345678"),
            )
            user_id = user.id
            token = issue_refresh_token(session, user_id)
            session.commit()

        yield test_engine, user_id, token
    finally:
        try:
            if user_id is not None:
                with Session(test_engine) as session:
                    # The foreign key cascades deletion to refresh tokens.
                    session.execute(delete(User).where(User.id == user_id))
                    session.commit()
        finally:
            test_engine.dispose()


def wait_for_blocked_sessions(session: Session, pids: list[int]) -> None:
    deadline = monotonic() + 8
    while monotonic() < deadline:
        if all(
            session.scalar(
                text("SELECT cardinality(pg_blocking_pids(:pid))"),
                {"pid": pid},
            )
            for pid in pids
        ):
            return
        sleep(0.02)
    pytest.fail("Concurrent requests did not wait for the PostgreSQL row lock")


@pytest.mark.parametrize("revoke_first", [False, True])
def test_concurrent_refresh_requests(
    concurrent_db: tuple[Engine, int, str],
    monkeypatch: pytest.MonkeyPatch,
    revoke_first: bool,
) -> None:
    test_engine, user_id, token = concurrent_db
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "true")
    pids: Queue[int] = Queue()

    def independent_session() -> Iterator[Session]:
        with Session(test_engine) as session:
            session.execute(text("SET LOCAL lock_timeout = '15s'"))
            session.execute(text("SET LOCAL statement_timeout = '20s'"))
            pid = session.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)
            pids.put(pid)
            yield session

    def refresh_request() -> tuple[int, str | None, str | None]:
        with TestClient(app, base_url="https://testserver") as client:
            response = client.post(
                "/auth/refresh",
                headers={**CSRF_HEADERS, "Cookie": f"refresh_token={token}"},
            )
            if response.status_code == 200:
                return (
                    response.status_code,
                    response.json()["access_token"],
                    response.cookies["refresh_token"],
                )
            assert "Set-Cookie" not in response.headers
            return response.status_code, None, None

    app.dependency_overrides[get_session] = independent_session
    try:
        with ThreadPoolExecutor(max_workers=2) as pool, Session(test_engine) as gate:
            locked = gate.scalar(
                select(RefreshToken)
                .where(RefreshToken.token_hash == hash_refresh_token(token))
                .with_for_update()
            )
            assert locked is not None
            if revoke_first:
                revoke_refresh_token(gate, token)
                gate.flush()

            try:
                futures = [pool.submit(refresh_request) for _ in range(2)]
                worker_pids = [pids.get(timeout=8) for _ in futures]
                assert worker_pids[0] != worker_pids[1]
                wait_for_blocked_sessions(gate, worker_pids)
                gate.commit()
            finally:
                # Release the gate even when an assertion fails.
                gate.rollback()

            results = [future.result(timeout=25) for future in futures]
    finally:
        app.dependency_overrides.pop(get_session, None)

    expected = [401, 401] if revoke_first else [200, 401]
    assert sorted(result[0] for result in results) == expected

    with Session(test_engine) as session:
        records = session.scalars(
            select(RefreshToken).where(RefreshToken.user_id == user_id)
        ).all()
        assert len(records) == (1 if revoke_first else 2)
        old = next(
            record
            for record in records
            if record.token_hash == hash_refresh_token(token)
        )
        assert old.revoked_at is not None
        active = [record for record in records if record.revoked_at is None]
        if revoke_first:
            assert not active
        else:
            assert len(active) == 1
            _, access_token, refresh_token = next(
                result for result in results if result[0] == 200
            )
            assert access_token is not None
            assert refresh_token is not None
            assert decode_access_token(access_token) == user_id
            assert active[0].token_hash == hash_refresh_token(refresh_token)

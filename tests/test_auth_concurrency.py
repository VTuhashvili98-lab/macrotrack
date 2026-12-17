from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from queue import Queue
from secrets import token_hex
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi import Request, Response
from fastapi.testclient import TestClient
from httpx2 import Response as ClientResponse
from sqlalchemy import delete, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.auth import set_refresh_cookie
from macrotrack.database import get_session
from macrotrack.main import app
from macrotrack.models.token import AuthSession, RefreshToken
from macrotrack.models.user import User
from macrotrack.schemas.user import UserCreate
from macrotrack.services.tokens import issue_refresh_token, revoke_refresh_token
from macrotrack.services.users import register_user
from macrotrack.tokens import decode_access_token, hash_refresh_token

CSRF_HEADERS = {"X-CSRF-Protection": "1"}


@pytest.fixture
def concurrent_db(
    independent_session_factory: sessionmaker[Session],
) -> Iterator[tuple[int, str]]:
    # Committed data is needed because separate connections cannot see
    # the uncommitted outer transaction of the ordinary test fixture.
    user_id = None
    try:
        with independent_session_factory() as session:
            user = register_user(
                session,
                UserCreate(username=f"race_{token_hex(8)}", password="12345678"),
            )
            user_id = user.id
            token = issue_refresh_token(session, user_id)
            session.commit()

        yield user_id, token
    finally:
        if user_id is not None:
            with independent_session_factory() as session:
                # The foreign key cascades deletion to refresh tokens.
                session.execute(delete(User).where(User.id == user_id))
                session.commit()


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
    concurrent_db: tuple[int, str],
    independent_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    revoke_first: bool,
) -> None:
    user_id, token = concurrent_db
    pids: Queue[int] = Queue()
    monkeypatch.setattr("macrotrack.auth.increment_counter", lambda key, seconds: 1)

    def independent_session() -> Iterator[Session]:
        with independent_session_factory() as session:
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

    with monkeypatch.context() as patch:
        patch.setitem(app.dependency_overrides, get_session, independent_session)
        with (
            ThreadPoolExecutor(max_workers=2) as pool,
            independent_session_factory() as gate,
        ):
            locked = gate.scalar(
                select(AuthSession)
                .join(RefreshToken, RefreshToken.session_id == AuthSession.id)
                .where(RefreshToken.token_hash == hash_refresh_token(token))
                .with_for_update(of=AuthSession)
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

    expected = [401, 401] if revoke_first else [200, 401]
    assert sorted(result[0] for result in results) == expected

    with independent_session_factory() as session:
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
        assert not active
        family = session.get(AuthSession, old.session_id)
        assert family is not None and family.revoked_at is not None
        if not revoke_first:
            _, access_token, refresh_token = next(
                result for result in results if result[0] == 200
            )
            assert access_token is not None
            assert refresh_token is not None
            assert decode_access_token(access_token) == user_id
            assert any(
                record.token_hash == hash_refresh_token(refresh_token)
                and record.revoked_at is not None
                for record in records
            )


def post_auth(path: str, token: str) -> ClientResponse:
    # Separate clients model independent requests, with the same initial cookie
    # when testing a race. They never share a cookie jar or a database session.
    with TestClient(app, base_url="https://testserver") as client:
        return client.post(
            path, headers={**CSRF_HEADERS, "Cookie": f"refresh_token={token}"}
        )


def assert_logged_out_family(
    session_factory: sessionmaker[Session],
    original_token: str,
    successor: str | None,
) -> None:
    # Check persisted revocation BEFORE attempting a replay. Replaying an old
    # token would itself revoke the family and could conceal a broken logout.
    expected_hashes = {hash_refresh_token(original_token)}
    if successor is not None:
        expected_hashes.add(hash_refresh_token(successor))

    with session_factory() as session:
        original = session.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == hash_refresh_token(original_token)
            )
        )
        assert original is not None
        family = session.get(AuthSession, original.session_id)
        assert family is not None and family.revoked_at is not None
        records = session.scalars(
            select(RefreshToken).where(RefreshToken.session_id == family.id)
        ).all()
        assert {record.token_hash for record in records} == expected_hashes
        assert all(record.revoked_at is not None for record in records)

    if successor is not None:
        rejected = post_auth("/auth/refresh", successor)
        assert rejected.status_code == 401
        assert "Set-Cookie" not in rejected.headers
    rejected = post_auth("/auth/refresh", original_token)
    assert rejected.status_code == 401
    assert "Set-Cookie" not in rejected.headers


@pytest.mark.parametrize("first_path", ["/auth/refresh", "/auth/logout"])
def test_logout_refresh_race(
    concurrent_db: tuple[int, str],
    independent_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    first_path: str,
) -> None:
    user_id, token = concurrent_db
    second_path = "/auth/logout" if first_path == "/auth/refresh" else "/auth/refresh"
    first_at_commit: Queue[int] = Queue()
    second_started: Queue[int] = Queue()
    release_commit = Event()

    # A login on another device must be unaffected.
    with independent_session_factory() as session:
        other_token = issue_refresh_token(session, user_id)
        session.commit()

    def request_session(request: Request) -> Iterator[Session]:
        with independent_session_factory() as session:
            session.execute(text("SET LOCAL lock_timeout = '15s'"))
            session.execute(text("SET LOCAL statement_timeout = '20s'"))
            pid = session.scalar(text("SELECT pg_backend_pid()"))
            assert isinstance(pid, int)

            def pause_before_commit(_: Session) -> None:
                first_at_commit.put(pid)
                if not release_commit.wait(timeout=15):
                    pytest.fail("First auth request was not released for commit")

            # Pause only the original pair of requests; later probes use
            # ordinary transactions, not another artificial barrier.
            if not release_commit.is_set():
                if request.url.path == first_path:
                    event.listen(session, "before_commit", pause_before_commit)
                else:
                    second_started.put(pid)
            yield session

    with monkeypatch.context() as patch:
        patch.setattr("macrotrack.auth.increment_counter", lambda key, seconds: 1)
        patch.setitem(app.dependency_overrides, get_session, request_session)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(post_auth, first_path, token)
            try:
                # The first request has completed its service operation but
                # still holds the family lock inside the real transaction.
                first_pid = first_at_commit.get(timeout=8)
                second = pool.submit(post_auth, second_path, token)
                second_pid = second_started.get(timeout=8)
                assert first_pid != second_pid
                with independent_session_factory() as monitor:
                    wait_for_blocked_sessions(monitor, [second_pid])
                    assert (
                        monitor.scalar(
                            text("SELECT :first = ANY(pg_blocking_pids(:second))"),
                            {"first": first_pid, "second": second_pid},
                        )
                        is True
                    )
            finally:
                release_commit.set()

            responses = {
                first_path: first.result(timeout=25),
                second_path: second.result(timeout=25),
            }

        logout = responses["/auth/logout"]
        refresh = responses["/auth/refresh"]
        assert logout.status_code == 204
        assert "max-age=0" in logout.headers["Set-Cookie"].lower()

        successor = None
        if first_path == "/auth/refresh":
            assert refresh.status_code == 200
            successor = refresh.cookies["refresh_token"]
            assert successor != token
        else:
            assert refresh.status_code == 401
            assert "Set-Cookie" not in refresh.headers

        assert_logged_out_family(independent_session_factory, token, successor)
        assert post_auth("/auth/refresh", other_token).status_code == 200


def test_logout_before_refresh_response_arrives(
    concurrent_db: tuple[int, str],
    independent_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, token = concurrent_db
    refresh_committed = Event()
    release_response = Event()

    def request_session() -> Iterator[Session]:
        with independent_session_factory() as session:
            yield session

    def delay_cookie(
        response: Response, token: str, *, expires_at: datetime | None = None
    ) -> None:
        # The router sets the cookie only after its transaction commits.
        # Simulate a delayed response, without changing database operations.
        refresh_committed.set()
        if not release_response.wait(timeout=15):
            pytest.fail("Delayed refresh response was not released")
        set_refresh_cookie(response, token, expires_at=expires_at)

    with monkeypatch.context() as patch:
        patch.setattr("macrotrack.auth.increment_counter", lambda key, seconds: 1)
        patch.setattr("macrotrack.routers.auth.set_refresh_cookie", delay_cookie)
        patch.setitem(app.dependency_overrides, get_session, request_session)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(post_auth, "/auth/refresh", token)
            try:
                assert refresh_committed.wait(timeout=8)
                logout = post_auth("/auth/logout", token)
                assert logout.status_code == 204
                assert "max-age=0" in logout.headers["Set-Cookie"].lower()
                assert not pending.done()
            finally:
                release_response.set()
            refresh = pending.result(timeout=25)

        # A late 200 response may carry a cookie, but it cannot resurrect the
        # refresh session after logout has committed.
        assert refresh.status_code == 200
        successor = refresh.cookies["refresh_token"]
        assert successor != token
        assert_logged_out_family(independent_session_factory, token, successor)

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis

from macrotrack.config import TEST_REDIS_DB, get_auth_settings
from macrotrack.redis_client import create_redis_client
from macrotrack.services.rate_limit import increment_counter


@pytest.fixture
def redis_test_state(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Redis, str]]:
    # Use a separate logical database and unique keys for each test.
    client = create_redis_client(db=TEST_REDIS_DB)
    prefix = f"test:rate_limit:{uuid4().hex}:"
    try:
        assert client.ping()
        monkeypatch.setattr("macrotrack.services.rate_limit.redis_client", client)
        yield client, prefix
    finally:
        try:
            for key in client.scan_iter(match=f"{prefix}*"):
                client.delete(key)
        finally:
            client.close()


def test_counter_does_not_extend_ttl(
    redis_test_state: tuple[Redis, str],
) -> None:
    client, prefix = redis_test_state
    key = prefix + "counter"

    assert increment_counter(key, 60) == 1
    assert 0 < client.pttl(key) <= 60_000
    # Shorten the existing TTL to make accidental renewal easy to detect.
    assert client.pexpire(key, 10_000)

    assert increment_counter(key, 60) == 2
    assert client.get(key) == "2"
    assert 0 < client.pttl(key) <= 10_000


def test_counter_restarts_after_expiry(
    redis_test_state: tuple[Redis, str],
) -> None:
    client, prefix = redis_test_state
    key = prefix + "counter"

    assert increment_counter(key, 1) == 1
    deadline = monotonic() + 4
    while client.exists(key) and monotonic() < deadline:
        sleep(0.02)

    assert not client.exists(key)
    assert increment_counter(key, 60) == 1
    assert 0 < client.pttl(key) <= 60_000


def test_concurrent_increments_are_atomic(
    redis_test_state: tuple[Redis, str],
) -> None:
    client, prefix = redis_test_state
    key = prefix + "counter"
    workers = 8
    barrier = Barrier(workers)

    def increment(_: int) -> int:
        barrier.wait(timeout=5)
        return increment_counter(key, 60)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = list(executor.map(increment, range(workers), timeout=10))

    assert sorted(results) == list(range(1, workers + 1))
    assert client.get(key) == str(workers)
    assert 0 < client.pttl(key) <= 60_000


def test_login_rate_limit_with_real_redis(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    redis_test_state: tuple[Redis, str],
) -> None:
    redis, prefix = redis_test_state

    def increment_test_counter(key: str, seconds: int) -> int:
        return increment_counter(prefix + key, seconds)

    # Replace the default test stub with the real counter.
    monkeypatch.setattr("macrotrack.auth.increment_counter", increment_test_counter)
    credentials = {
        "username": f"missing_{uuid4().hex[:16]}",
        "password": "12345678",
    }
    headers = {"X-CSRF-Protection": "1"}

    settings = get_auth_settings()
    for _ in range(settings.login_rate_limit):
        response = client.post("/auth/login", json=credentials, headers=headers)
        assert response.status_code == 401

    response = client.post("/auth/login", json=credentials, headers=headers)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(settings.login_rate_window_seconds)

    keys = list(redis.scan_iter(match=f"{prefix}*"))
    assert len(keys) == 1
    assert redis.get(keys[0]) == str(settings.login_rate_limit + 1)
    assert redis.ttl(keys[0]) > 0


def test_auth_rate_limit_buckets_and_refresh_recovery(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    redis_test_state: tuple[Redis, str],
) -> None:
    redis, prefix = redis_test_state
    monkeypatch.setenv("REGISTRATION_RATE_LIMIT", "2")
    monkeypatch.setenv("REGISTRATION_RATE_WINDOW_SECONDS", "17")
    monkeypatch.setenv("REFRESH_RATE_LIMIT", "2")
    monkeypatch.setenv("REFRESH_RATE_WINDOW_SECONDS", "23")
    get_auth_settings.cache_clear()
    monkeypatch.setattr(
        "macrotrack.auth.increment_counter",
        lambda key, seconds: increment_counter(prefix + key, seconds),
    )
    credentials = {"username": f"limit_{uuid4().hex[:16]}", "password": "12345678"}
    headers = {"X-CSRF-Protection": "1"}
    assert client.post("/users", json=credentials).status_code == 201
    assert client.post("/users", json=credentials).status_code == 409
    blocked_registration = client.post(
        "/users",
        json={
            **credentials,
            "username": f"limit_{uuid4().hex[:16]}",
        },
        headers={"X-Forwarded-For": "192.0.2.123"},
    )
    assert blocked_registration.status_code == 429
    assert blocked_registration.headers["Retry-After"] == "17"
    # Registration's quota doesn't consume login or refresh allowance.
    assert (
        client.post("/auth/login", json=credentials, headers=headers).status_code == 200
    )
    assert client.post("/auth/refresh", headers=headers).status_code == 200
    assert client.post("/auth/refresh", headers=headers).status_code == 200
    cookie = client.cookies.get("refresh_token")
    blocked_refresh = client.post("/auth/refresh", headers=headers)
    assert blocked_refresh.status_code == 429
    assert blocked_refresh.headers["Retry-After"] == "23"
    assert client.cookies.get("refresh_token") == cookie
    assert "Set-Cookie" not in blocked_refresh.headers

    keys = list(redis.scan_iter(match=f"{prefix}*"))
    assert len(keys) == 3
    for action, count, ttl in (
        ("registration", 3, 17),
        ("login", 1, 60),
        ("refresh", 3, 23),
    ):
        key = next(k for k in keys if f"rate_limit:{action}:ip:" in k)
        assert redis.get(key) == str(count)
        assert 0 < redis.ttl(key) <= ttl
        if action == "refresh":
            # Simulate window expiry; the rate-limited request did not revoke
            # or rotate the cookie, so normal refresh can resume.
            assert redis.pexpire(key, 1)
            deadline = monotonic() + 2
            while redis.exists(key) and monotonic() < deadline:
                sleep(0.01)
            assert not redis.exists(key)
    assert client.post("/auth/refresh", headers=headers).status_code == 200
    assert client.cookies.get("refresh_token") != cookie
    # Logout must remain available even when the refresh quota is exhausted.
    assert client.post("/auth/refresh", headers=headers).status_code == 200
    assert client.post("/auth/refresh", headers=headers).status_code == 429
    assert client.post("/auth/logout", headers=headers).status_code == 204

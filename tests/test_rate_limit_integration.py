from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from macrotrack.auth import LOGIN_RATE_LIMIT
from macrotrack.services.rate_limit import increment_counter


@pytest.fixture
def redis_test_state(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[Redis, str]]:
    # Use a separate logical database and unique keys for each test.
    client = Redis(
        host="127.0.0.1",
        port=6379,
        db=15,
        decode_responses=True,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
        retry=Retry(NoBackoff(), 0),
    )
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

    for _ in range(LOGIN_RATE_LIMIT):
        response = client.post("/auth/login", json=credentials, headers=headers)
        assert response.status_code == 401

    response = client.post("/auth/login", json=credentials, headers=headers)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"

    keys = list(redis.scan_iter(match=f"{prefix}*"))
    assert len(keys) == 1
    assert redis.get(keys[0]) == str(LOGIN_RATE_LIMIT + 1)
    assert redis.ttl(keys[0]) > 0

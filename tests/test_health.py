import asyncio
from collections.abc import Iterator
from unittest.mock import AsyncMock

import psycopg
import pytest
from fastapi.testclient import TestClient
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError

from macrotrack.config import (
    TEST_DATABASE_NAME,
    TEST_REDIS_DB,
    DatabaseSettings,
    RedisSettings,
    get_database_settings,
    get_redis_settings,
)
from macrotrack.main import app
from macrotrack.routers import health as health_router
from macrotrack.services.health import check_postgresql, check_redis


@pytest.fixture
def health_client() -> Iterator[TestClient]:
    # No session fixture: even when dependencies are down, the API must respond.
    with TestClient(app) as client:
        yield client


def test_liveness_does_not_check_dependencies(
    health_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    postgres = AsyncMock(side_effect=AssertionError("unexpected database connection"))
    redis = AsyncMock(side_effect=AssertionError("unexpected Redis connection"))
    monkeypatch.setattr(health_router, "check_postgresql", postgres)
    monkeypatch.setattr(health_router, "check_redis", redis)

    response = health_client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["Cache-Control"] == "no-store"
    postgres.assert_not_called()
    redis.assert_not_called()


@pytest.mark.parametrize(
    ("postgresql", "redis", "expected_status"),
    [(True, True, 200), (False, True, 503), (True, False, 503), (False, False, 503)],
)
def test_readiness_checks_both_dependencies(
    health_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    postgresql: bool,
    redis: bool,
    expected_status: int,
) -> None:
    postgres_probe = AsyncMock(return_value=postgresql)
    redis_probe = AsyncMock(return_value=redis)
    monkeypatch.setattr(health_router, "check_postgresql", postgres_probe)
    monkeypatch.setattr(health_router, "check_redis", redis_probe)

    response = health_client.get("/health/ready")

    assert response.status_code == expected_status
    assert response.json() == {
        "status": "ok" if postgresql and redis else "unavailable",
        "postgresql": "ok" if postgresql else "unavailable",
        "redis": "ok" if redis else "unavailable",
    }
    assert response.headers["Cache-Control"] == "no-store"
    postgres_probe.assert_awaited_once()
    redis_probe.assert_awaited_once()


@pytest.mark.parametrize("healthy", [True, False])
def test_legacy_health_checks_only_postgresql(
    health_client: TestClient, monkeypatch: pytest.MonkeyPatch, healthy: bool
) -> None:
    postgres = AsyncMock(return_value=healthy)
    redis = AsyncMock(side_effect=AssertionError("unexpected Redis connection"))
    monkeypatch.setattr(health_router, "check_postgresql", postgres)
    monkeypatch.setattr(health_router, "check_redis", redis)

    response = health_client.get("/health")

    assert response.status_code == (200 if healthy else 503)
    assert response.json() == {"status": "ok" if healthy else "unavailable"}
    assert response.headers["Cache-Control"] == "no-store"
    postgres.assert_awaited_once()
    redis.assert_not_called()


def test_readiness_checks_dependencies_concurrently(
    health_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    postgres_started = asyncio.Event()
    redis_started = asyncio.Event()

    async def postgres_probe(settings: DatabaseSettings, *, timeout: float) -> bool:
        postgres_started.set()
        async with asyncio.timeout(1):
            await redis_started.wait()
        return True

    async def redis_probe(settings: RedisSettings, *, timeout: float) -> bool:
        redis_started.set()
        async with asyncio.timeout(1):
            await postgres_started.wait()
        return True

    monkeypatch.setattr(health_router, "check_postgresql", postgres_probe)
    monkeypatch.setattr(health_router, "check_redis", redis_probe)

    assert health_client.get("/health/ready").status_code == 200


def test_dependency_errors_are_sanitized(
    health_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        psycopg.AsyncConnection,
        "connect",
        AsyncMock(side_effect=psycopg.OperationalError("private database credentials")),
    )
    monkeypatch.setattr(
        Redis, "ping", AsyncMock(side_effect=RedisConnectionError("private Redis host"))
    )

    response = health_client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "unavailable",
        "postgresql": "unavailable",
        "redis": "unavailable",
    }
    assert "private" not in response.text


@pytest.mark.parametrize("dependency", ["postgresql", "redis"])
def test_probe_times_out(monkeypatch: pytest.MonkeyPatch, dependency: str) -> None:
    cancelled = False

    async def stalled_probe(**_kwargs: object) -> bool:
        nonlocal cancelled
        try:
            await asyncio.sleep(10)
        finally:
            cancelled = True
        return True

    stalled = AsyncMock(side_effect=stalled_probe)
    if dependency == "postgresql":
        monkeypatch.setattr(psycopg.AsyncConnection, "connect", stalled)
        result = asyncio.run(check_postgresql(get_database_settings(), timeout=0.01))
    else:
        monkeypatch.setattr(Redis, "ping", stalled)
        result = asyncio.run(check_redis(get_redis_settings(), timeout=0.01))
    assert result is False
    assert cancelled
    stalled.assert_awaited_once()


def test_postgresql_connection_closed_on_query_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = AsyncMock(spec=psycopg.AsyncConnection)
    connection.execute.side_effect = psycopg.OperationalError("query failed")
    monkeypatch.setattr(
        psycopg.AsyncConnection, "connect", AsyncMock(return_value=connection)
    )

    assert not asyncio.run(check_postgresql(get_database_settings(), timeout=2))
    connection.execute.assert_awaited_once_with("SELECT 1")
    connection.close.assert_awaited_once()


def test_redis_unexpected_ping_result_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(Redis, "ping", AsyncMock(return_value=False))
    assert not asyncio.run(check_redis(get_redis_settings(), timeout=2))


def test_readiness_with_real_dependencies(
    health_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Check the CI/local test database, never the application's data.
    test_settings = get_database_settings().model_copy(
        update={"postgres_db": TEST_DATABASE_NAME}
    )

    def get_test_database_settings() -> DatabaseSettings:
        return test_settings

    async def check_test_redis(settings: RedisSettings, *, timeout: float) -> bool:
        return await check_redis(settings, timeout=timeout, db=TEST_REDIS_DB)

    monkeypatch.setattr(
        health_router, "get_database_settings", get_test_database_settings
    )
    monkeypatch.setattr(health_router, "check_redis", check_test_redis)

    response = health_client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "postgresql": "ok", "redis": "ok"}
    assert health_client.get("/health").json() == {"status": "ok"}

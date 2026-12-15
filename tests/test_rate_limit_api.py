from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from macrotrack.auth import LOGIN_RATE_LIMIT, LOGIN_RATE_WINDOW_SECONDS


def test_login_rate_limit_rejects_before_authentication(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counter = Mock(return_value=LOGIN_RATE_LIMIT + 1)
    authenticate = Mock(side_effect=AssertionError("Authentication must not run"))
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    monkeypatch.setattr("macrotrack.routers.auth.authenticate_user", authenticate)

    response = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
        headers={"X-CSRF-Protection": "1"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(LOGIN_RATE_WINDOW_SECONDS)
    assert response.headers["Cache-Control"] == "no-store"
    counter.assert_called_once()
    key, seconds = counter.call_args.args
    assert key.startswith("rate_limit:login:ip:")
    assert seconds == LOGIN_RATE_WINDOW_SECONDS
    authenticate.assert_not_called()


def test_login_rate_limit_fails_closed(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counter = Mock(side_effect=ConnectionError("Redis unavailable"))
    authenticate = Mock(side_effect=AssertionError("Authentication must not run"))
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    monkeypatch.setattr("macrotrack.routers.auth.authenticate_user", authenticate)

    response = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
        headers={"X-CSRF-Protection": "1"},
    )

    assert response.status_code == 503
    assert response.headers["Cache-Control"] == "no-store"
    authenticate.assert_not_called()

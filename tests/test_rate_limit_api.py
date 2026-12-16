from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from macrotrack.config import get_auth_settings


def test_login_rate_limit_rejects_before_authentication(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_auth_settings()
    counter = Mock(return_value=settings.login_rate_limit + 1)
    authenticate = Mock(side_effect=AssertionError("Authentication must not run"))
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    monkeypatch.setattr("macrotrack.routers.auth.authenticate_user", authenticate)

    response = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
        headers={"X-CSRF-Protection": "1"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == str(settings.login_rate_window_seconds)
    assert response.headers["Cache-Control"] == "no-store"
    counter.assert_called_once()
    key, seconds = counter.call_args.args
    assert key.startswith("rate_limit:login:ip:")
    assert seconds == settings.login_rate_window_seconds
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

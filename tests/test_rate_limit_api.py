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


@pytest.mark.parametrize(
    ("action", "url", "service"),
    [
        ("registration", "/users", "macrotrack.routers.users.register_user"),
        ("refresh", "/auth/refresh", "macrotrack.routers.auth.rotate_refresh_token"),
    ],
)
@pytest.mark.parametrize("unavailable", [False, True])
def test_new_rate_limits_block_before_expensive_work(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    url: str,
    service: str,
    unavailable: bool,
) -> None:
    settings = get_auth_settings()
    limit = getattr(settings, f"{action}_rate_limit")
    window = getattr(settings, f"{action}_rate_window_seconds")
    counter = (
        Mock(side_effect=ConnectionError("Redis unavailable"))
        if unavailable
        else Mock(return_value=limit + 1)
    )
    handler = Mock(side_effect=AssertionError("Handler must not run"))
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    monkeypatch.setattr(service, handler)
    client.cookies.set("refresh_token", "A" * 43)
    response = client.post(
        url,
        json={"username": "Valeriy", "password": "12345678"}
        if action == "registration"
        else None,
        headers={"X-CSRF-Protection": "1", "X-Forwarded-For": "192.0.2.123"},
    )
    assert response.status_code == (503 if unavailable else 429)
    assert response.headers["Cache-Control"] == "no-store"
    if not unavailable:
        assert response.headers["Retry-After"] == str(window)
    else:
        assert "Retry-After" not in response.headers
    assert "Set-Cookie" not in response.headers
    counter.assert_called_once()
    key, seconds = counter.call_args.args
    assert key.startswith(f"rate_limit:{action}:ip:")
    assert "192.0.2.123" not in key
    assert "Valeriy" not in key and "A" * 43 not in key
    assert seconds == window
    handler.assert_not_called()


def test_invalid_refresh_cookie_counts_but_failed_csrf_does_not(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    counter = Mock(return_value=1)
    rotate = Mock(side_effect=AssertionError("Invalid cookie must not be rotated"))
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    monkeypatch.setattr("macrotrack.routers.auth.rotate_refresh_token", rotate)
    assert client.post("/auth/refresh").status_code == 403
    counter.assert_not_called()
    assert (
        client.post("/auth/refresh", headers={"X-CSRF-Protection": "1"}).status_code
        == 401
    )
    counter.assert_called_once()
    assert counter.call_args.args[0].startswith("rate_limit:refresh:ip:")
    rotate.assert_not_called()


@pytest.mark.parametrize("action", ["registration", "refresh"])
def test_missing_client_address_fails_closed(
    action: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi import HTTPException, Request

    from macrotrack.auth import (
        require_refresh_rate_limit,
        require_registration_rate_limit,
    )

    guard = (
        require_registration_rate_limit
        if action == "registration"
        else require_refresh_rate_limit
    )
    counter = Mock()
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)
    with pytest.raises(HTTPException) as exc:
        guard(Request({"type": "http", "client": None}))
    assert exc.value.status_code == 503
    counter.assert_not_called()

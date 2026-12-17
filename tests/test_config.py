from pathlib import Path
from unittest.mock import Mock

import jwt
import pytest
from fastapi import HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from pydantic import ValidationError

from macrotrack.auth import require_admin, set_refresh_cookie
from macrotrack.config import (
    JWT_ALGORITHM,
    AuthSettings,
    CleanupSettings,
    DatabaseSettings,
    HealthSettings,
    RedisSettings,
    get_auth_settings,
)
from macrotrack.tokens import create_access_token, decode_access_token


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    for model in (
        DatabaseSettings,
        RedisSettings,
        AuthSettings,
        CleanupSettings,
        HealthSettings,
    ):
        for name in model.model_fields:
            monkeypatch.delenv(name.upper(), raising=False)
            monkeypatch.delenv(name, raising=False)
    get_auth_settings.cache_clear()
    return tmp_path


def write_env(path: Path) -> None:
    (path / ".env").write_text(
        "POSTGRES_USER=local_user\n"
        "POSTGRES_PASSWORD=local_password\n"
        "POSTGRES_DB=local_db\n"
        "JWT_SECRET_KEY=local_test_jwt_secret_not_for_production\n"
        "ADMIN_API_KEY=local_test_admin_key_not_for_production\n"
        "UNRELATED_SETTING=ignored\n",
        encoding="utf-8",
    )


def test_load_defaults_from_dotenv(isolated_env: Path) -> None:
    write_env(isolated_env)
    database = DatabaseSettings.model_validate({})
    redis = RedisSettings()
    auth = get_auth_settings()
    cleanup = CleanupSettings()
    assert HealthSettings().health_check_timeout_seconds == 2.0

    assert database.postgres_user == "local_user"
    assert database.postgres_password.get_secret_value() == "local_password"
    assert database.postgres_db == "local_db"
    assert database.postgres_host == redis.redis_host == "127.0.0.1"
    assert database.postgres_port == 5432
    assert redis.redis_port == 6379
    assert redis.redis_connect_timeout == redis.redis_socket_timeout == 1.0
    assert auth.access_token_expire_minutes == 15
    assert cleanup.auth_session_retention_days == 7
    assert cleanup.auth_cleanup_batch_size == 1000
    assert cleanup.auth_cleanup_interval_seconds == 3600
    assert auth.refresh_token_expire_days == 30
    assert auth.auth_session_expire_days == 90
    assert auth.refresh_cookie_secure is True
    assert auth.login_rate_limit == 5
    assert auth.login_rate_window_seconds == 60
    assert auth.registration_rate_limit == 5
    assert auth.registration_rate_window_seconds == 60
    assert auth.refresh_rate_limit == 30
    assert auth.refresh_rate_window_seconds == 60
    assert "local_password" not in repr(database)
    assert "local_test_admin_key_not_for_production" not in repr(auth)
    assert "local_test_jwt_secret" not in repr(auth)


def test_environment_overrides_dotenv(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(isolated_env)
    monkeypatch.setenv("POSTGRES_HOST", "db")
    monkeypatch.setenv("POSTGRES_PORT", "5433")
    monkeypatch.setenv("POSTGRES_DB", "environment_db")
    monkeypatch.setenv("REDIS_HOST", "redis")
    monkeypatch.setenv("REDIS_PORT", "6380")
    monkeypatch.setenv("REDIS_CONNECT_TIMEOUT", "2.5")
    monkeypatch.setenv("HEALTH_CHECK_TIMEOUT_SECONDS", "3.5")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "false")

    database = DatabaseSettings.model_validate({})
    redis = RedisSettings()
    assert database.postgres_host == "db"
    assert database.postgres_port == 5433
    assert database.postgres_db == "environment_db"
    assert redis.redis_host == "redis"
    assert redis.redis_port == 6380
    assert redis.redis_connect_timeout == 2.5
    assert HealthSettings().health_check_timeout_seconds == 3.5
    assert get_auth_settings().refresh_cookie_secure is False


@pytest.mark.parametrize(
    ("model", "variable", "value"),
    [
        (DatabaseSettings, "POSTGRES_PORT", "65536"),
        (DatabaseSettings, "POSTGRES_USER", " "),
        (DatabaseSettings, "POSTGRES_PASSWORD", ""),
        (RedisSettings, "REDIS_PORT", "0"),
        (RedisSettings, "REDIS_CONNECT_TIMEOUT", "0"),
        (RedisSettings, "REDIS_SOCKET_TIMEOUT", "nan"),
        (HealthSettings, "HEALTH_CHECK_TIMEOUT_SECONDS", "0"),
        (HealthSettings, "HEALTH_CHECK_TIMEOUT_SECONDS", "inf"),
        (HealthSettings, "HEALTH_CHECK_TIMEOUT_SECONDS", "31"),
        (AuthSettings, "JWT_SECRET_KEY", ""),
        (AuthSettings, "JWT_SECRET_KEY", "a" * 31),
        (AuthSettings, "ADMIN_API_KEY", "b" * 31),
        (AuthSettings, "ADMIN_API_KEY", "replace_with_a_long_random_secret"),
        (AuthSettings, "ADMIN_API_KEY", " "),
        (AuthSettings, "ACCESS_TOKEN_EXPIRE_MINUTES", "0"),
        (AuthSettings, "REFRESH_TOKEN_EXPIRE_DAYS", "-1"),
        (AuthSettings, "AUTH_SESSION_EXPIRE_DAYS", "0"),
        (AuthSettings, "AUTH_SESSION_EXPIRE_DAYS", "3651"),
        (CleanupSettings, "AUTH_SESSION_RETENTION_DAYS", "-1"),
        (CleanupSettings, "AUTH_CLEANUP_BATCH_SIZE", "0"),
        (CleanupSettings, "AUTH_CLEANUP_BATCH_SIZE", "10001"),
        (CleanupSettings, "AUTH_CLEANUP_INTERVAL_SECONDS", "59"),
        (AuthSettings, "REFRESH_COOKIE_SECURE", "0"),
        (AuthSettings, "REFRESH_COOKIE_SECURE", "typo"),
        (AuthSettings, "LOGIN_RATE_LIMIT", "0"),
        (AuthSettings, "LOGIN_RATE_WINDOW_SECONDS", "2147483648"),
        (AuthSettings, "REGISTRATION_RATE_LIMIT", "0"),
        (AuthSettings, "REGISTRATION_RATE_WINDOW_SECONDS", "2147483648"),
        (AuthSettings, "REFRESH_RATE_LIMIT", "-1"),
        (AuthSettings, "REFRESH_RATE_WINDOW_SECONDS", "0"),
    ],
)
def test_invalid_configuration(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    model: type[AuthSettings]
    | type[DatabaseSettings]
    | type[RedisSettings]
    | type[CleanupSettings]
    | type[HealthSettings],
    variable: str,
    value: str,
) -> None:
    write_env(isolated_env)
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError) as error:
        model.model_validate({})
    assert variable.lower() in str(error.value)


@pytest.mark.parametrize("model", [DatabaseSettings, AuthSettings])
def test_required_settings_have_no_defaults(
    isolated_env: Path, model: type[DatabaseSettings] | type[AuthSettings]
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate({})


def test_auth_configuration_is_cached(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(isolated_env)
    first = get_auth_settings()
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "9")
    assert get_auth_settings() is first
    assert first.login_rate_limit == 5
    get_auth_settings.cache_clear()
    assert get_auth_settings().login_rate_limit == 9


def test_configured_token_and_cookie_lifetimes(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(isolated_env)
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "7")
    monkeypatch.setenv("REFRESH_TOKEN_EXPIRE_DAYS", "2")
    monkeypatch.setenv("REFRESH_COOKIE_SECURE", "false")
    settings = get_auth_settings()

    token = create_access_token(42)
    payload = jwt.decode(
        token,
        settings.jwt_secret_key.get_secret_value(),
        algorithms=[JWT_ALGORITHM],
    )
    assert payload["exp"] - payload["iat"] == 7 * 60
    assert decode_access_token(token) == 42

    response = Response()
    set_refresh_cookie(response, "test-token")
    header = response.headers["Set-Cookie"].lower()
    assert "max-age=172800" in header
    assert "; secure" not in header
    assert "httponly" in header
    assert response.headers["Cache-Control"] == "no-store"


def test_configured_admin_key(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_env(isolated_env)
    monkeypatch.setenv("ADMIN_API_KEY", "different-admin-key-not-for-production")
    require_admin(
        HTTPAuthorizationCredentials(
            scheme="Bearer", credentials="different-admin-key-not-for-production"
        )
    )
    with pytest.raises(HTTPException) as error:
        require_admin(
            HTTPAuthorizationCredentials(
                scheme="Bearer", credentials="local_test_admin_key_not_for_production"
            )
        )
    assert error.value.status_code == 401


def test_configured_login_rate_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "2")
    monkeypatch.setenv("LOGIN_RATE_WINDOW_SECONDS", "17")
    get_auth_settings.cache_clear()
    counter = Mock(return_value=3)
    monkeypatch.setattr("macrotrack.auth.increment_counter", counter)

    response = client.post(
        "/auth/login",
        json={"username": "Valeriy", "password": "12345678"},
        headers={"X-CSRF-Protection": "1"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "17"
    assert counter.call_args.args[1] == 17


def test_independent_keys(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET_KEY", "a" * 32)
    monkeypatch.setenv("ADMIN_API_KEY", "a" * 32)
    with pytest.raises(ValidationError, match="must differ") as error:
        get_auth_settings()
    assert "a" * 32 not in str(error.value)
    monkeypatch.setenv("ADMIN_API_KEY", "b" * 32)
    assert get_auth_settings().admin_api_key.get_secret_value() == "b" * 32

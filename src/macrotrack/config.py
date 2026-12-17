from functools import lru_cache
from typing import Annotated, Final, Self

from pydantic import (
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

# Fixed API and security policies, not deployment options.
JWT_ALGORITHM: Final = "HS256"
REFRESH_COOKIE_NAME: Final = "refresh_token"
REFRESH_COOKIE_PATH: Final = "/auth"
REFRESH_COOKIE_HTTPONLY: Final = True
REFRESH_COOKIE_SAMESITE: Final = "lax"
DEFAULT_PAGE_SIZE: Final = 100
MAX_PAGE_SIZE: Final = 100
MAX_INT32: Final = 2_147_483_647
MAX_PAGE_OFFSET: Final = MAX_INT32

# Keep the integration test resources separate from the application's data.
TEST_DATABASE_NAME: Final = "macrotrack_test"
TEST_REDIS_DB: Final = 15

NonBlankText = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
Port = Annotated[int, Field(ge=1, le=65535)]
Timeout = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class _Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )


class DatabaseSettings(_Settings):
    postgres_user: NonBlankText
    postgres_password: SecretStr
    postgres_db: NonBlankText
    postgres_host: NonBlankText = "127.0.0.1"
    postgres_port: Port = 5432

    @field_validator("postgres_password")
    @classmethod
    def validate_password(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("Database password must not be blank")
        return value


class RedisSettings(_Settings):
    redis_host: NonBlankText = "127.0.0.1"
    redis_port: Port = 6379
    redis_connect_timeout: Timeout = 1.0
    redis_socket_timeout: Timeout = 1.0


class HealthSettings(_Settings):
    health_check_timeout_seconds: Timeout = Field(default=2.0, le=30)


class CleanupSettings(_Settings):
    auth_session_retention_days: int = Field(default=7, ge=0, le=3650)
    auth_cleanup_batch_size: int = Field(default=1000, ge=1, le=10_000)
    auth_cleanup_interval_seconds: int = Field(default=3600, ge=60, le=604_800)


class AuthSettings(_Settings):
    jwt_secret_key: SecretStr
    admin_api_key: SecretStr
    access_token_expire_minutes: int = Field(default=15, ge=1, le=525_600)
    refresh_token_expire_days: int = Field(default=30, ge=1, le=3650)
    auth_session_expire_days: int = Field(default=90, ge=1, le=3650)
    refresh_cookie_secure: bool = True
    login_rate_limit: int = Field(default=5, ge=1, le=MAX_INT32)
    login_rate_window_seconds: int = Field(default=60, ge=1, le=MAX_INT32)
    registration_rate_limit: int = Field(default=5, ge=1, le=MAX_INT32)
    registration_rate_window_seconds: int = Field(default=60, ge=1, le=MAX_INT32)
    refresh_rate_limit: int = Field(default=30, ge=1, le=MAX_INT32)
    refresh_rate_window_seconds: int = Field(default=60, ge=1, le=MAX_INT32)

    @field_validator("jwt_secret_key", "admin_api_key")
    @classmethod
    def validate_secret(cls, value: SecretStr) -> SecretStr:
        secret = value.get_secret_value()
        if len(secret.strip().encode()) < 32 or secret in {
            "replace_with_a_random_secret_of_at_least_32_bytes",
            "replace_with_a_long_random_secret",
        }:
            raise ValueError("Generate an independent secret of at least 32 bytes")
        return value

    @model_validator(mode="after")
    def independent_keys(self) -> Self:
        if self.jwt_secret_key == self.admin_api_key:
            raise ValueError("JWT_SECRET_KEY and ADMIN_API_KEY must differ")
        return self

    @field_validator("refresh_cookie_secure", mode="before")
    @classmethod
    def validate_cookie_secure(cls, value: object) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            if value.lower() == "true":
                return True
            if value.lower() == "false":
                return False
        raise ValueError("REFRESH_COOKIE_SECURE must be true or false")


# Load each group once per process. Database migrations only need database settings.
# model_validate invokes BaseSettings' environment-loading initializer while
# allowing required fields to be provided by the settings sources.
@lru_cache
def get_database_settings() -> DatabaseSettings:
    return DatabaseSettings.model_validate({})


@lru_cache
def get_redis_settings() -> RedisSettings:
    return RedisSettings()


@lru_cache
def get_health_settings() -> HealthSettings:
    return HealthSettings()


@lru_cache
def get_auth_settings() -> AuthSettings:
    return AuthSettings.model_validate({})

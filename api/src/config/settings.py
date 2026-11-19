import os
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from urllib.parse import urlsplit

from pydantic import (
    AliasChoices,
    BaseModel,
    Field,
    SecretStr,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class SsoProvider(BaseModel):
    """One OpenID Connect provider, configured through APP_SSO_PROVIDERS (JSON)."""

    id: str = Field(pattern=r"^[a-z0-9-]{1,32}$")
    name: str = Field(min_length=1)
    issuer: str
    client_id: str = Field(min_length=1)
    client_secret: SecretStr
    scopes: str = "openid email profile"

    @field_validator("issuer")
    @classmethod
    def check_issuer(cls, value: str) -> str:
        parts = urlsplit(value)
        if not parts.hostname:
            raise ValueError("issuer must be an absolute URL")
        # Plain http only for a local provider (tests, development).
        if parts.scheme != "https" and not (
            parts.scheme == "http" and parts.hostname in _LOOPBACK_HOSTS
        ):
            raise ValueError("issuer must use https")
        return value.rstrip("/")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        secrets_dir="/run/secrets",
        # A validation error must never echo an input value (SSO client secrets).
        hide_input_in_errors=True,
    )
    db_user: str = "user"
    db_password: SecretStr = "password"
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str = "middleware"
    db_sslmode: Literal[
        "disable", "allow", "prefer", "require", "verify-ca", "verify-full"
    ] = "disable"
    db_sslrootcert: Path | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    session_ttl_minutes: int = 60
    # Every login answers in (at least) this time, success or failure, so the
    # response time does not reveal whether the username exists. Must stay above
    # the real worst-case login duration (argon2 verify + DB queries).
    login_response_time_ms: int = 500
    # IANA timezone (e.g. "Europe/Paris") used to render datetimes in API
    # responses. Storage (timestamptz) and comparisons always stay in UTC.
    timezone: str = "UTC"
    # Odoo HTTP calls: overall deadline per call (DNS, connect, send and read),
    # maximum size of an answer, and operator exceptions to the private-address
    # block (comma-separated host names and/or CIDR networks).
    odoo_timeout_seconds: float = Field(default=60, gt=0)
    odoo_max_response_bytes: int = Field(default=50 * 1024 * 1024, gt=0)
    odoo_allowed_hosts: str = ""
    # JSON-2 endpoint: largest request body accepted from an app (413 beyond).
    json2_max_request_bytes: int = Field(default=50 * 1024 * 1024, gt=0)
    # Call logs (Lot 5): metadata kept log_retention_days, debug-window bodies
    # log_payload_retention_days.
    log_retention_days: int = Field(default=180, gt=0)
    log_payload_retention_days: int = Field(default=7, gt=0)
    # Read paths of the logs routes (search, stats, export): a query running
    # longer than this is cancelled by Postgres and answered with a 503.
    log_query_timeout_ms: int = Field(default=30000, gt=0)
    # Single sign-on (OpenID Connect). public_url: browser-facing root of the UI,
    # without trailing slash (required when a provider is set). The callback URL a
    # provider must allow is {public_url}{api_prefix}/auth/sso/{id}/callback.
    public_url: str | None = None
    api_prefix: str = "/api"
    # JSON list of providers (see SsoProvider). /run/secrets can only supply the
    # whole APP_SSO_PROVIDERS value (the JSON, secrets included), not a single
    # client_secret.
    sso_providers: list[SsoProvider] = []
    # With at least one provider, password login and signup are off unless this
    # escape hatch is set.
    local_login_fallback: bool = False
    # Fernet key for EncryptedString columns. Generated into .env by `uv run dev`
    # if missing; must be provided explicitly in production.
    # WARNING: losing or changing it makes already-encrypted data unreadable.
    # ENCRYPTION_KEY (unprefixed) is still accepted for backward compatibility.
    encryption_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("APP_ENCRYPTION_KEY", "ENCRYPTION_KEY"),
    )

    @field_validator("encryption_key")
    @classmethod
    def check_encryption_key(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            try:
                Fernet(value.get_secret_value())
            except ValueError as exc:
                raise ValueError(
                    "invalid encryption key: expected a Fernet key "
                    "(32 url-safe base64-encoded bytes)"
                ) from exc
        return value

    @field_validator("timezone")
    @classmethod
    def check_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"unknown timezone {value!r}: expected an IANA name such as "
                f"'UTC' or 'Europe/Paris'"
            ) from exc
        return value

    @field_validator("public_url")
    @classmethod
    def check_public_url(cls, value: str | None) -> str | None:
        if value is not None:
            parts = urlsplit(value)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError("public_url must be an absolute http(s) URL")
            if value.endswith("/"):
                raise ValueError("public_url must not end with a slash")
        return value

    @field_validator("api_prefix")
    @classmethod
    def check_api_prefix(cls, value: str) -> str:
        if value and (not value.startswith("/") or value.endswith("/")):
            raise ValueError("api_prefix must start with '/' and not end with '/'")
        return value

    @property
    def password_login_enabled(self) -> bool:
        return not self.sso_providers or self.local_login_fallback

    @property
    def tzinfo(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls,
        init_settings,
        env_settings,
        dotenv_settings,
        file_secret_settings,
    ):
        # Docker secrets (/run/secrets) only exist in containers: skip them in dev.
        if os.getenv("APP_ENV") == "dev":
            return init_settings, env_settings, dotenv_settings
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    @model_validator(mode="after")
    def check_ca_cert(self):
        # verify-ca / verify-full need the CA that signed the Postgres server cert.
        if self.db_sslmode in ("verify-ca", "verify-full"):
            if self.db_sslrootcert is None or not self.db_sslrootcert.is_file():
                raise ValueError(
                    f"sslmode={self.db_sslmode} requires db_sslrootcert to be an "
                    f"existing file (got {self.db_sslrootcert})"
                )
        return self

    @model_validator(mode="after")
    def check_sso(self):
        if not self.sso_providers:
            return self
        if self.public_url is None:
            raise ValueError("SSO providers require APP_PUBLIC_URL")
        ids = [provider.id for provider in self.sso_providers]
        if len(set(ids)) != len(ids):
            raise ValueError("SSO provider ids must be unique")
        return self

    @model_validator(mode="after")
    def check_production(self):
        # Unsafe settings stop the start outside dev. Messages name the setting
        # only: a value (key, password) is never printed.
        if os.getenv("APP_ENV") == "dev":
            return self
        problems = []
        if self.encryption_key is None:
            problems.append("APP_ENCRYPTION_KEY is required")
        if self.db_password.get_secret_value() == "password":
            problems.append("APP_DB_PASSWORD must not be the default value")
        if self.login_response_time_ms <= 0:
            problems.append(
                "APP_LOGIN_RESPONSE_TIME_MS must be above 0 "
                "(login timing protection)"
            )
        if problems:
            raise ValueError(
                "unsafe production settings (set APP_ENV=dev for development): "
                + "; ".join(problems)
            )
        return self

    def production_warnings(self) -> list[str]:
        """Settings that are allowed but worth a log line at start (not in dev)."""
        if os.getenv("APP_ENV") == "dev":
            return []
        warnings = []
        if self.db_sslmode == "disable":
            warnings.append(
                "APP_DB_SSLMODE=disable: database traffic is not encrypted"
            )
        return warnings

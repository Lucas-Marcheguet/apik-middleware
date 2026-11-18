import os
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from cryptography.fernet import Fernet
from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="APP_",
        env_file=".env",
        secrets_dir="/run/secrets",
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

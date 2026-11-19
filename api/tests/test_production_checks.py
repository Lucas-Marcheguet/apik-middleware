"""Production checks: with APP_ENV != dev, unsafe settings stop the start."""

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from config.settings import Settings

KEY = Fernet.generate_key().decode()
SSO = (
    '[{"id":"g","name":"G","issuer":"https://accounts.example.com",'
    '"client_id":"c","client_secret":"super-secret-value"}]'
)


@pytest.fixture
def prod(monkeypatch):
    """A valid production environment; tests break one thing at a time."""
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.setenv("APP_ENCRYPTION_KEY", KEY)
    monkeypatch.setenv("APP_DB_PASSWORD", "a-real-db-password")
    monkeypatch.setenv("APP_LOGIN_RESPONSE_TIME_MS", "500")
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("APP_DB_SSLMODE", raising=False)
    return monkeypatch


def make() -> Settings:
    return Settings(_env_file=None)


def refusal(match: str) -> str:
    with pytest.raises(ValidationError, match=match) as exc:
        make()
    return str(exc.value)


def test_valid_production_settings_start(prod):
    assert make().db_password.get_secret_value() == "a-real-db-password"


def test_missing_encryption_key_refused(prod):
    prod.delenv("APP_ENCRYPTION_KEY")
    refusal("APP_ENCRYPTION_KEY")


def test_default_db_password_refused(prod):
    prod.delenv("APP_DB_PASSWORD")
    message = refusal("APP_DB_PASSWORD")
    assert "password'" not in message.replace("APP_DB_PASSWORD", "")


def test_sso_without_public_url_refused(prod):
    prod.setenv("APP_SSO_PROVIDERS", SSO)
    prod.delenv("APP_PUBLIC_URL", raising=False)
    message = refusal("APP_PUBLIC_URL")
    assert "super-secret-value" not in message


def test_disabled_login_timing_refused(prod):
    prod.setenv("APP_LOGIN_RESPONSE_TIME_MS", "0")
    refusal("APP_LOGIN_RESPONSE_TIME_MS")


def test_refusals_never_print_secrets(prod):
    prod.setenv("APP_LOGIN_RESPONSE_TIME_MS", "0")
    message = refusal("APP_LOGIN_RESPONSE_TIME_MS")
    assert KEY not in message
    assert "a-real-db-password" not in message


def test_dev_skips_every_check(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    monkeypatch.delenv("APP_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("APP_DB_PASSWORD", raising=False)
    monkeypatch.setenv("APP_LOGIN_RESPONSE_TIME_MS", "0")
    settings = make()
    assert settings.login_response_time_ms == 0


def test_sslmode_disable_is_only_a_warning(prod):
    prod.setenv("APP_DB_SSLMODE", "disable")
    settings = make()
    warnings = settings.production_warnings()
    assert len(warnings) == 1 and "APP_DB_SSLMODE" in warnings[0]


def test_no_warning_with_ssl_and_utc(prod):
    prod.setenv("APP_DB_SSLMODE", "require")
    prod.setenv("APP_TIMEZONE", "UTC")
    assert make().production_warnings() == []


def test_no_warning_in_dev(monkeypatch):
    monkeypatch.setenv("APP_ENV", "dev")
    assert make().production_warnings() == []

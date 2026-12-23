"""Unit tests for Phase 1: configuration, security, and logging."""

from __future__ import annotations

import logging

import pytest

from app.config.settings import ConfigurationError, load_settings
from app.utils.logger import REDACTED, SensitiveDataFilter


def test_load_settings_missing_token_raises_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """TC-006: Missing TELEGRAM_BOT_TOKEN must raise ConfigurationError."""
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    with pytest.raises(ConfigurationError, match="TELEGRAM_BOT_TOKEN"):
        load_settings(load_env=False)


def test_load_settings_placeholder_token_raises_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Placeholder token from .env.example must be rejected."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "your_bot_token_here")

    with pytest.raises(ConfigurationError, match="TELEGRAM_BOT_TOKEN"):
        load_settings(load_env=False)


def test_load_settings_valid_values(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valid environment variables should populate Settings properly."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345")
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("ADMIN_IDS", "111111, 222222")
    monkeypatch.setenv("DATABASE_PATH", "data/custom.db")

    settings = load_settings(load_env=False)

    assert settings.bot_token == "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345"
    assert settings.app_env == "production"
    assert settings.log_level == "DEBUG"
    assert settings.admin_ids == (111111, 222222)
    assert settings.database_path == "data/custom.db"
    # Token must not leak in repr()
    assert "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345" not in repr(settings)


def test_load_settings_invalid_admin_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Non-numeric ADMIN_IDS should raise ConfigurationError."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345")
    monkeypatch.setenv("ADMIN_IDS", "12345,not_a_number")

    with pytest.raises(ConfigurationError, match="ADMIN_IDS"):
        load_settings(load_env=False)


def test_load_settings_invalid_log_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """Invalid LOG_LEVEL should raise ConfigurationError."""
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345")
    monkeypatch.setenv("LOG_LEVEL", "VERBOSE")

    with pytest.raises(ConfigurationError, match="LOG_LEVEL"):
        load_settings(load_env=False)


def test_sensitive_data_filter_redacts_token() -> None:
    """Bot token must be redacted from log records."""
    secret = "987654321:AAH_SecretTokenExample1234567890"
    log_filter = SensitiveDataFilter(sensitive_values=[secret])

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Request to https://api.telegram.org/bot%s/getMe",
        args=(secret,),
        exc_info=None,
    )

    assert log_filter.filter(record) is True
    assert secret not in record.getMessage()
    assert REDACTED in record.getMessage()

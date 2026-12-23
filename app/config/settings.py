"""Application settings loaded securely from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from app.utils.time_utils import parse_hhmm

PLACEHOLDER_TOKENS = {
    "your_bot_token_here",
    "YOUR_BOT_TOKEN_HERE",
    "changeme",
    "replace_me",
}

VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
DEFAULT_KNOWLEDGE_BASE_PATH = "app/config/knowledge_base.md"


class ConfigurationError(ValueError):
    """Raised when required application configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration for the Telegram bot."""

    bot_token: str = field(repr=False)
    app_env: str = "development"
    log_level: str = "INFO"
    log_file: str = ""
    admin_ids: tuple[int, ...] = ()
    admin_notify_group_id: int | None = None
    notify_admin_on_message: bool = True
    database_path: str = "data/bot.db"
    rate_limit_max_messages: int = 10
    rate_limit_window_seconds: int = 60
    fallback_cooldown_seconds: int = 90
    brand_name: str = "Gendigital.id"
    website_url: str = "https://gendigital-web.gendigital-id.workers.dev/"
    contact_telegram_url: str = "https://t.me/gendigital_id"
    business_hours_start: str = "08:00"
    business_hours_end: str = "20:00"
    timezone: str = "Asia/Jakarta"
    ai_enabled: bool = False
    ai_api_key: str = field(default="", repr=False)
    ai_model: str = "gpt-4o-mini"
    ai_api_base_url: str = "https://api.openai.com/v1"
    knowledge_base_path: str = DEFAULT_KNOWLEDGE_BASE_PATH


def _parse_bool(raw_value: str | None, default: bool = False) -> bool:
    if raw_value is None or not raw_value.strip():
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_positive_int(raw_value: str | None, default: int, field_name: str) -> int:
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = int(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(
            f"Nilai {field_name} tidak valid: '{raw_value}'. Harus berupa angka positif."
        ) from exc
    if value <= 0:
        raise ConfigurationError(
            f"Nilai {field_name} harus lebih besar dari 0."
        )
    return value


def _parse_optional_int(raw_value: str | None, field_name: str) -> int | None:
    if raw_value is None or not raw_value.strip():
        return None
    try:
        return int(raw_value.strip())
    except ValueError as exc:
        raise ConfigurationError(
            f"Nilai {field_name} tidak valid: '{raw_value}'. Harus berupa angka ID Telegram."
        ) from exc


def _parse_hhmm_setting(raw_value: str | None, default: str, field_name: str) -> str:
    candidate = (raw_value or default).strip()
    try:
        parse_hhmm(candidate)
    except ValueError as exc:
        raise ConfigurationError(
            f"Nilai {field_name} tidak valid: '{candidate}'. Gunakan format HH:MM (mis. 08:00)."
        ) from exc
    return candidate


def _parse_admin_ids(raw_value: str | None) -> tuple[int, ...]:
    """Parse comma-separated Telegram admin user IDs into a tuple of integers."""
    if not raw_value or not raw_value.strip():
        return ()

    parsed_ids: list[int] = []
    for item in raw_value.split(","):
        cleaned = item.strip()
        if not cleaned:
            continue
        try:
            parsed_ids.append(int(cleaned))
        except ValueError as exc:
            raise ConfigurationError(
                f"Nilai ADMIN_IDS tidak valid: '{cleaned}'. Harus berupa angka Telegram User ID."
            ) from exc

    return tuple(parsed_ids)


def load_settings(
    env_file: str | Path | None = None,
    *,
    load_env: bool = True,
) -> Settings:
    """Load and validate application settings from environment variables."""
    if load_env:
        load_dotenv(dotenv_path=env_file, override=False)

    bot_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if not bot_token or bot_token in PLACEHOLDER_TOKENS:
        raise ConfigurationError(
            "TELEGRAM_BOT_TOKEN belum dikonfigurasi. "
            "Salin .env.example menjadi .env lalu isi TELEGRAM_BOT_TOKEN dari @BotFather."
        )

    app_env = (os.getenv("APP_ENV") or "development").strip().lower()
    log_level = (os.getenv("LOG_LEVEL") or "INFO").strip().upper()
    if log_level not in VALID_LOG_LEVELS:
        raise ConfigurationError(
            f"LOG_LEVEL tidak valid: '{log_level}'. "
            f"Pilihan yang didukung: {', '.join(sorted(VALID_LOG_LEVELS))}."
        )

    log_file = (os.getenv("LOG_FILE") or "").strip()
    admin_ids = _parse_admin_ids(os.getenv("ADMIN_IDS"))
    admin_notify_group_id = _parse_optional_int(
        os.getenv("ADMIN_NOTIFY_GROUP_ID"), "ADMIN_NOTIFY_GROUP_ID"
    )
    notify_admin_on_message = _parse_bool(
        os.getenv("NOTIFY_ADMIN_ON_MESSAGE"), default=True
    )
    database_path = (os.getenv("DATABASE_PATH") or "data/bot.db").strip()
    rate_limit_max_messages = _parse_positive_int(
        os.getenv("RATE_LIMIT_MAX_MESSAGES"), 10, "RATE_LIMIT_MAX_MESSAGES"
    )
    rate_limit_window_seconds = _parse_positive_int(
        os.getenv("RATE_LIMIT_WINDOW_SECONDS"), 60, "RATE_LIMIT_WINDOW_SECONDS"
    )
    fallback_cooldown_seconds = _parse_positive_int(
        os.getenv("FALLBACK_COOLDOWN_SECONDS"), 90, "FALLBACK_COOLDOWN_SECONDS"
    )
    brand_name = (os.getenv("BRAND_NAME") or "Gendigital.id").strip()
    website_url = (
        os.getenv("WEBSITE_URL")
        or "https://gendigital-web.gendigital-id.workers.dev/"
    ).strip()
    contact_telegram_url = (
        os.getenv("CONTACT_TELEGRAM_URL") or "https://t.me/gendigital_id"
    ).strip()
    business_hours_start = _parse_hhmm_setting(
        os.getenv("BUSINESS_HOURS_START"), "08:00", "BUSINESS_HOURS_START"
    )
    business_hours_end = _parse_hhmm_setting(
        os.getenv("BUSINESS_HOURS_END"), "20:00", "BUSINESS_HOURS_END"
    )
    timezone_name = (os.getenv("TIMEZONE") or "Asia/Jakarta").strip()

    ai_enabled = _parse_bool(os.getenv("AI_ENABLED"), default=False)
    ai_api_key = (os.getenv("AI_API_KEY") or "").strip()
    ai_model = (os.getenv("AI_MODEL") or "gpt-4o-mini").strip()
    ai_api_base_url = (
        os.getenv("AI_API_BASE_URL") or "https://api.openai.com/v1"
    ).strip()
    knowledge_base_path = (
        os.getenv("KNOWLEDGE_BASE_PATH") or DEFAULT_KNOWLEDGE_BASE_PATH
    ).strip()

    return Settings(
        bot_token=bot_token,
        app_env=app_env,
        log_level=log_level,
        log_file=log_file,
        admin_ids=admin_ids,
        admin_notify_group_id=admin_notify_group_id,
        notify_admin_on_message=notify_admin_on_message,
        database_path=database_path,
        rate_limit_max_messages=rate_limit_max_messages,
        rate_limit_window_seconds=rate_limit_window_seconds,
        fallback_cooldown_seconds=fallback_cooldown_seconds,
        brand_name=brand_name,
        website_url=website_url,
        contact_telegram_url=contact_telegram_url,
        business_hours_start=business_hours_start,
        business_hours_end=business_hours_end,
        timezone=timezone_name,
        ai_enabled=ai_enabled,
        ai_api_key=ai_api_key,
        ai_model=ai_model,
        ai_api_base_url=ai_api_base_url,
        knowledge_base_path=knowledge_base_path,
    )

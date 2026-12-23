"""Centralized logging configuration with sensitive data redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Pattern matching standard Telegram Bot API tokens (e.g. 123456789:ABCdef...)
TELEGRAM_TOKEN_PATTERN = re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{20,}\b")
REDACTED = "[REDACTED]"


class SensitiveDataFilter(logging.Filter):
    """Logging filter that masks bot tokens and other sensitive values."""

    def __init__(self, sensitive_values: Iterable[str] = ()) -> None:
        super().__init__()
        self._sensitive_values = [val for val in sensitive_values if val]

    def _redact(self, text: str) -> str:
        masked = TELEGRAM_TOKEN_PATTERN.sub(REDACTED, text)
        for secret in self._sensitive_values:
            if secret in masked:
                masked = masked.replace(secret, REDACTED)
        return masked

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except Exception:
            rendered = str(record.msg)

        sanitized = self._redact(rendered)
        if sanitized != rendered:
            record.msg = sanitized
            record.args = ()
        return True


def setup_logging(
    level: str = "INFO",
    sensitive_values: Iterable[str] = (),
    log_file: str | Path | None = None,
) -> logging.Logger:
    """Configure root logging with consistent format, secret redaction, and optional file rotation."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)

    root_logger = logging.getLogger()
    root_logger.setLevel(numeric_level)

    # Clear existing handlers to avoid duplicate logs on repeated calls
    for handler in list(root_logger.handlers):
        handler.close()
        root_logger.removeHandler(handler)

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    redaction_filter = SensitiveDataFilter(sensitive_values)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(redaction_filter)
    root_logger.addHandler(console_handler)

    if log_file:
        log_path = Path(log_file)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            filename=str(log_path),
            maxBytes=5 * 1024 * 1024,  # 5 MB per file
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(redaction_filter)
        root_logger.addHandler(file_handler)

    # Reduce noisy HTTP request logs that may include Bot API URLs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    return logging.getLogger("telegram_auto_reply_bot")


def get_logger(name: str) -> logging.Logger:
    """Return a named logger instance."""
    return logging.getLogger(name)

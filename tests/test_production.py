"""Unit tests for Phase 6 production readiness: rotating file logs, preflight check, security."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.main import main
from app.utils.logger import REDACTED, setup_logging


def test_rotating_file_logging_redacts_secrets(tmp_path: Path) -> None:
    """Production log file should record messages while redacting bot tokens & API keys."""
    log_file = tmp_path / "logs" / "bot.log"
    secret_token = "123456789:AAH_ProductionSecretToken12345678"
    secret_api_key = "sk-test-secret-api-key-99999"

    logger = setup_logging(
        level="INFO",
        sensitive_values=[secret_token, secret_api_key],
        log_file=log_file,
    )
    logger.info("Booting bot with token=%s and ai_key=%s", secret_token, secret_api_key)

    # Flush and close handlers before reading file on Windows
    root = logging.getLogger()
    for handler in list(root.handlers):
        handler.flush()
        handler.close()
        root.removeHandler(handler)

    content = log_file.read_text(encoding="utf-8")
    assert secret_token not in content
    assert secret_api_key not in content
    assert REDACTED in content


def test_preflight_check_succeeds_with_valid_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`main(['--check'])` validates config and initializes SQLite cleanly."""
    db_file = tmp_path / "preflight.db"
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345")
    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("LOG_FILE", raising=False)

    exit_code = main(["--check"])

    assert exit_code == 0
    assert db_file.exists()


def test_gitignore_protects_secrets_and_runtime_files() -> None:
    """Security audit: .gitignore must ignore .env, SQLite DBs, and logs."""
    gitignore = Path(__file__).resolve().parent.parent / ".gitignore"
    content = gitignore.read_text(encoding="utf-8")

    assert ".env" in content
    assert "data/*.db" in content
    assert "logs/" in content

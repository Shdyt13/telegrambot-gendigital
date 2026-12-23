"""Unit tests for Phase 2 Telegram handlers and application wiring."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.config.settings import Settings
from app.handlers import (
    handle_text_message,
    handle_unsupported_message,
    help_command,
    start_command,
)
from app.main import build_application
from app.services.response_service import (
    DEFAULT_BOT_REPLY,
    EMPTY_MESSAGE_REPLY,
    UNSUPPORTED_MESSAGE_REPLY,
)


def _make_update(
    *,
    text: str | None = None,
    first_name: str | None = "Andi",
    user_id: int = 123456,
) -> SimpleNamespace:
    message = SimpleNamespace(
        text=text,
        reply_text=AsyncMock(),
    )
    user = SimpleNamespace(id=user_id, first_name=first_name)
    return SimpleNamespace(effective_message=message, effective_user=user)


def test_start_command_replies_with_greeting() -> None:
    """TC-001: /start greets the user and explains bot usage."""
    update = _make_update(text="/start", first_name="Siti")
    context = SimpleNamespace(args=[], bot_data={})

    asyncio.run(start_command(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    sent_text = update.effective_message.reply_text.await_args.args[0]
    assert "Siti" in sent_text
    assert "Gendigital.id" in sent_text


def test_help_command_replies_with_guidance() -> None:
    """TC-002: /help lists commands and interaction guide."""
    update = _make_update(text="/help")
    context = SimpleNamespace()

    asyncio.run(help_command(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    sent_text = update.effective_message.reply_text.await_args.args[0]
    assert "/start" in sent_text
    assert "/help" in sent_text


def test_handle_text_message_sends_keyword_reply() -> None:
    """TC-003: Incoming text message with keyword 'Halo' receives greeting reply."""
    update = _make_update(text="Halo bot")
    context = SimpleNamespace(bot_data={})

    asyncio.run(handle_text_message(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    sent_text = update.effective_message.reply_text.await_args.args[0]
    assert "Halo juga" in sent_text


def test_handle_text_message_sends_fallback_for_unknown_text() -> None:
    """TC-005: Unrecognized text message receives default fallback reply."""
    update = _make_update(text="Pesan acak tidak dikenal xyz")
    context = SimpleNamespace(bot_data={})

    asyncio.run(handle_text_message(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    sent_text = update.effective_message.reply_text.await_args.args[0]
    assert DEFAULT_BOT_REPLY in sent_text


def test_handle_text_message_empty_whitespace() -> None:
    """Whitespace-only message receives empty message notice."""
    update = _make_update(text="   ")
    context = SimpleNamespace(bot_data={})

    asyncio.run(handle_text_message(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    assert update.effective_message.reply_text.await_args.args[0] == EMPTY_MESSAGE_REPLY


def test_handle_unsupported_message() -> None:
    """Non-text message receives polite attachment acknowledgement."""
    update = _make_update(text=None)
    context = SimpleNamespace(bot_data={})

    asyncio.run(handle_unsupported_message(update, context))

    update.effective_message.reply_text.assert_awaited_once()
    sent_text = update.effective_message.reply_text.await_args.args[0]
    assert "lampiran" in sent_text.lower()


def test_handle_repeated_messages_consistently() -> None:
    """TC-008: Repeated messages are processed reliably without state issues."""
    context = SimpleNamespace(bot_data={})

    async def run_multiple() -> None:
        for i in range(5):
            update = _make_update(text=f"Kalimat umum ke-{i}")
            await handle_text_message(update, context)
            update.effective_message.reply_text.assert_awaited_once()
            assert DEFAULT_BOT_REPLY in update.effective_message.reply_text.await_args.args[0]

    asyncio.run(run_multiple())


def test_build_application_registers_phase2_handlers(tmp_path) -> None:
    """Application must register all handlers and initialize shared services & DB."""
    settings = Settings(
        bot_token="123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345",
        database_path=str(tmp_path / "bot_test.db"),
    )
    app = build_application(settings)

    # 7 public commands + 12 admin commands + 1 callback query + 2 message handlers = 22
    assert len(app.handlers[0]) == 22
    assert len(app.error_handlers) >= 1
    assert "settings" in app.bot_data
    assert "db_repository" in app.bot_data
    assert "auto_reply_engine" in app.bot_data
    assert "ai_service" in app.bot_data
    assert "rate_limiter" in app.bot_data
    assert "error_monitor" in app.bot_data
    assert "message_processor" in app.bot_data
    assert "response_service" in app.bot_data

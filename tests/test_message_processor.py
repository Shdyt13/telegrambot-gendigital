"""Unit tests for MessageProcessor and ResponseService (Phase 2)."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock

from telegram.error import NetworkError

from app.services.message_processor import MessageProcessor
from app.services.response_service import (
    DEFAULT_BOT_REPLY,
    EMPTY_MESSAGE_REPLY,
    UNSUPPORTED_MESSAGE_REPLY,
    ResponseService,
)


def test_process_text_valid_message_matches_rule() -> None:
    """Valid text with known keyword should match rule and return rule reply."""
    processor = MessageProcessor()
    result = processor.process_text("Halo, saya ingin bertanya")

    assert result.is_valid is True
    assert result.status == "matched_rule"
    assert result.matched_rule == "greeting"
    assert result.matched_keyword == "halo"
    assert "Halo juga" in result.reply_text


def test_process_text_unknown_message_returns_fallback() -> None:
    """Valid text without matching keyword should return default fallback."""
    processor = MessageProcessor()
    result = processor.process_text("Ini kalimat acak tanpa kata kunci")

    assert result.is_valid is True
    assert result.status == "default_fallback"
    assert result.matched_rule is None
    assert result.reply_text == DEFAULT_BOT_REPLY


def test_process_text_empty_and_whitespace() -> None:
    """Empty or whitespace-only text must be handled cleanly."""
    processor = MessageProcessor()

    for empty_input in (None, "", "   ", "\n\t  "):
        result = processor.process_text(empty_input)
        assert result.is_valid is False
        assert result.status == "empty_message"
        assert result.reply_text == EMPTY_MESSAGE_REPLY


def test_process_unsupported_message() -> None:
    """Unsupported non-text message must return guidance reply."""
    processor = MessageProcessor()
    result = processor.process_unsupported()

    assert result.is_valid is False
    assert result.status == "unsupported_message"
    assert result.reply_text == UNSUPPORTED_MESSAGE_REPLY


def test_build_start_message_with_and_without_name() -> None:
    """Start message should personalize greeting when first_name is provided."""
    with_name = ResponseService.build_start_message("Budi")
    without_name = ResponseService.build_start_message(None)

    assert "Budi" in with_name
    assert "Gendigital.id" in with_name
    assert "Halo!" in without_name


def test_send_reply_handles_telegram_error() -> None:
    """TC-007: Telegram API error during reply must be handled gracefully."""
    service = ResponseService()
    mock_message = AsyncMock()
    mock_message.reply_text.side_effect = NetworkError("Connection reset")

    delivered = asyncio.run(service.send_reply(mock_message, "Tes balasan"))

    assert delivered is False
    mock_message.reply_text.assert_awaited_once()


def test_send_reply_handles_none_message() -> None:
    """Sending reply when effective_message is None should return False safely."""
    service = ResponseService()
    delivered = asyncio.run(service.send_reply(None, "Tes balasan"))
    assert delivered is False

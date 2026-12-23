"""Core message processing service with rule-based engine, cooldown, and optional AI."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.services.ai_service import AIService
from app.services.auto_reply import AutoReplyEngine
from app.services.response_service import ResponseService, escape_html


@dataclass(frozen=True)
class ProcessResult:
    """Result of processing an incoming user message."""

    reply_text: str
    is_valid: bool
    status: str
    matched_rule: str | None = None
    matched_category: str | None = None
    matched_keyword: str | None = None
    should_reply: bool = True


def should_suppress_fallback(
    last_fallback_at: str | None,
    cooldown_seconds: int = 90,
    *,
    now: datetime | None = None,
) -> bool:
    """Return True if a fallback reply was already sent within cooldown_seconds."""
    if not last_fallback_at or cooldown_seconds <= 0:
        return False

    current = now if now is not None else datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)

    parsed: datetime | None = None
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed = datetime.strptime(last_fallback_at.strip(), fmt)
            break
        except ValueError:
            continue

    if parsed is None:
        try:
            parsed = datetime.fromisoformat(last_fallback_at.strip())
        except ValueError:
            return False

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)

    elapsed = (current - parsed).total_seconds()
    return 0 <= elapsed < cooldown_seconds


class MessageProcessor:
    """Validates and processes incoming messages via AutoReplyEngine and optional AI."""

    def __init__(
        self,
        auto_reply_engine: AutoReplyEngine | None = None,
        response_service: ResponseService | None = None,
        ai_service: AIService | None = None,
    ) -> None:
        self._response_service = response_service or ResponseService()
        self._engine = auto_reply_engine or AutoReplyEngine.from_json_file()
        self._ai_service = ai_service

    @property
    def engine(self) -> AutoReplyEngine:
        """Return the underlying AutoReplyEngine instance."""
        return self._engine

    def process_text(self, text: str | None) -> ProcessResult:
        """Synchronously validate and match text against configured auto-reply rules."""
        if text is None or not text.strip():
            return ProcessResult(
                reply_text=self._response_service.build_empty_message_reply(),
                is_valid=False,
                status="empty_message",
            )

        match_result = self._engine.match(text)
        if match_result.matched:
            return ProcessResult(
                reply_text=match_result.response_text,
                is_valid=True,
                status="matched_rule",
                matched_rule=match_result.rule_name,
                matched_category=match_result.category,
                matched_keyword=match_result.matched_keyword,
            )

        return ProcessResult(
            reply_text=match_result.response_text,
            is_valid=True,
            status="default_fallback",
        )

    async def process_text_async(
        self,
        text: str | None,
        *,
        suppress_fallback: bool = False,
    ) -> ProcessResult:
        """Process text with rule engine first, then optional AI fallback (Section 7.3)."""
        rule_result = self.process_text(text)
        if rule_result.status != "default_fallback":
            return rule_result

        if self._ai_service is not None and self._ai_service.is_enabled and text:
            ai_reply = await self._ai_service.generate_fallback_reply(text)
            if ai_reply:
                return ProcessResult(
                    reply_text=escape_html(ai_reply),
                    is_valid=True,
                    status="ai_response",
                )

        if suppress_fallback:
            return ProcessResult(
                reply_text="",
                is_valid=True,
                status="fallback_cooldown",
                should_reply=False,
            )

        return rule_result

    def process_unsupported(self) -> ProcessResult:
        """Generate a response for unsupported (non-text) messages."""
        return ProcessResult(
            reply_text=self._response_service.build_unsupported_message_reply(),
            is_valid=False,
            status="unsupported_message",
        )

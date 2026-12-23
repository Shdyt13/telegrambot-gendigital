"""Business logic and message processing services."""

from app.services.ai_service import (
    AIService,
    BaseAIProvider,
    OpenAICompatibleAIProvider,
)
from app.services.auto_reply import (
    DEFAULT_FALLBACK_RESPONSE,
    DEFAULT_RULES_PATH,
    AutoReplyEngine,
    AutoReplyRule,
    MatchResult,
)
from app.services.message_processor import (
    MessageProcessor,
    ProcessResult,
    should_suppress_fallback,
)
from app.services.response_service import (
    ResponseService,
    escape_html,
    split_telegram_message,
)

__all__ = [
    "AIService",
    "AutoReplyEngine",
    "AutoReplyRule",
    "BaseAIProvider",
    "DEFAULT_FALLBACK_RESPONSE",
    "DEFAULT_RULES_PATH",
    "MatchResult",
    "MessageProcessor",
    "OpenAICompatibleAIProvider",
    "ProcessResult",
    "ResponseService",
    "escape_html",
    "should_suppress_fallback",
    "split_telegram_message",
]

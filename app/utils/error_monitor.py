"""Lightweight in-memory error monitor for admin observability."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class ErrorEvent:
    """Single recorded application error event."""

    timestamp: str
    error_type: str
    message: str


class ErrorMonitor:
    """Tracks recent runtime errors and total error count."""

    def __init__(self, max_recent: int = 20) -> None:
        self._total_errors = 0
        self._recent: deque[ErrorEvent] = deque(maxlen=max(1, max_recent))

    @property
    def total_errors(self) -> int:
        return self._total_errors

    def record(self, error: BaseException | str) -> ErrorEvent:
        """Record an exception or error message."""
        self._total_errors += 1
        if isinstance(error, BaseException):
            error_type = type(error).__name__
            message = str(error) or error_type
        else:
            error_type = "Error"
            message = str(error)

        event = ErrorEvent(
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
            error_type=error_type,
            message=message[:200],
        )
        self._recent.appendleft(event)
        return event

    def recent_errors(self, limit: int = 5) -> list[ErrorEvent]:
        """Return up to `limit` most recent error events."""
        return list(self._recent)[: max(1, limit)]

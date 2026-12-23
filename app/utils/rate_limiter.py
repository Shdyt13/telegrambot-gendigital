"""In-memory sliding-window rate limiter to protect against user spam."""

from __future__ import annotations

import time
from collections import deque


class RateLimiter:
    """Limits the number of messages a user can send within a sliding time window."""

    def __init__(self, max_messages: int = 10, window_seconds: int = 60) -> None:
        self._max_messages = max(1, max_messages)
        self._window_seconds = max(1, window_seconds)
        self._timestamps: dict[int, deque[float]] = {}

    @property
    def max_messages(self) -> int:
        return self._max_messages

    @property
    def window_seconds(self) -> int:
        return self._window_seconds

    def is_allowed(self, user_id: int, *, now: float | None = None) -> bool:
        """Return True if user_id is within the rate limit, False if throttled."""
        current = time.monotonic() if now is None else now
        cutoff = current - self._window_seconds

        bucket = self._timestamps.setdefault(user_id, deque())
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= self._max_messages:
            return False

        bucket.append(current)
        return True

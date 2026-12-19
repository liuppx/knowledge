from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class FixedWindowRateLimiter:
    """Single-process rate limiter for the current single-API-process deployment."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._counters: dict[tuple[str, str], tuple[int, int]] = {}
        self._calls = 0

    def check(self, key: str, bucket: str, limit: int, *, now: float | None = None) -> RateLimitResult:
        current = time.monotonic() if now is None else now
        window = int(current // self.window_seconds)
        retry_after = max(1, self.window_seconds - int(current % self.window_seconds))
        counter_key = (bucket, key)
        with self._lock:
            previous_window, count = self._counters.get(counter_key, (window, 0))
            if previous_window != window:
                count = 0
            allowed = count < limit
            if allowed:
                count += 1
            self._counters[counter_key] = (window, count)
            self._calls += 1
            if self._calls % 256 == 0:
                self._counters = {
                    existing_key: value
                    for existing_key, value in self._counters.items()
                    if value[0] >= window
                }
            return RateLimitResult(
                allowed=allowed,
                limit=limit,
                remaining=max(0, limit - count),
                retry_after_seconds=retry_after,
            )

    def clear(self) -> None:
        with self._lock:
            self._counters.clear()
            self._calls = 0


rate_limiter = FixedWindowRateLimiter()

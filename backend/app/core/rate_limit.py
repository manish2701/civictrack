"""Simple in-memory login rate limiter.

Failed login attempts are tracked per key (client IP + email). After
``MAX_FAILED_ATTEMPTS`` failures inside ``WINDOW_SECONDS`` further login
attempts for that key are rejected with ``429`` until the window passes.
A successful login clears the counter.

This is deliberately dependency-free and process-local: it fits the
single-worker local demo scope. It does not coordinate across multiple
Uvicorn workers or survive restarts — a shared store (e.g. Redis) would
be needed for a multi-worker deployment.
"""

import threading
import time
from collections import defaultdict, deque

MAX_FAILED_ATTEMPTS = 10
WINDOW_SECONDS = 300  # 5 minutes


class LoginRateLimiter:
    """Sliding-window limiter for failed login attempts."""

    def __init__(
        self,
        max_failed_attempts: int = MAX_FAILED_ATTEMPTS,
        window_seconds: int = WINDOW_SECONDS,
    ) -> None:
        self.max_failed_attempts = max_failed_attempts
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        attempts = self._failures[key]
        cutoff = now - self.window_seconds
        while attempts and attempts[0] <= cutoff:
            attempts.popleft()
        return attempts

    def is_blocked(self, key: str) -> bool:
        """Return True when ``key`` has exhausted its failed attempts."""
        with self._lock:
            return len(self._prune(key, time.monotonic())) >= self.max_failed_attempts

    def record_failure(self, key: str) -> None:
        """Record one failed login attempt for ``key``."""
        with self._lock:
            now = time.monotonic()
            self._prune(key, now).append(now)

    def reset_key(self, key: str) -> None:
        """Clear recorded failures for ``key`` (called after a good login)."""
        with self._lock:
            self._failures.pop(key, None)

    def reset_all(self) -> None:
        """Clear all recorded failures. Used by tests between cases."""
        with self._lock:
            self._failures.clear()


# Shared instance used by the auth router.
login_rate_limiter = LoginRateLimiter()

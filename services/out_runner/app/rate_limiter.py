"""Thread-safe token-bucket rate limiter for target throughput control."""

from __future__ import annotations

import threading
import time


class TokenBucketRateLimiter:
    """Limits requests per second across concurrent worker threads."""

    def __init__(self, target_rps: float | None) -> None:
        self._target_rps = float(target_rps) if target_rps and target_rps > 0 else None
        self._lock = threading.Lock()
        self._next_allowed: float = 0.0

    @property
    def target_rps(self) -> float | None:
        return self._target_rps

    def acquire(self, stop_event: threading.Event | None = None) -> bool:
        """Wait until next token is available. Returns False if stop_event triggers."""
        if self._target_rps is None:
            return not (stop_event and stop_event.is_set())

        interval = 1.0 / self._target_rps
        with self._lock:
            now = time.monotonic()
            if self._next_allowed <= now:
                self._next_allowed = now + interval
                wait_sec = 0.0
            else:
                wait_sec = self._next_allowed - now
                self._next_allowed += interval

        if wait_sec > 0:
            if stop_event is not None:
                if stop_event.wait(timeout=wait_sec):
                    return False
            else:
                time.sleep(wait_sec)
        return not (stop_event and stop_event.is_set())

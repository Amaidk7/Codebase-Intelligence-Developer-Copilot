import math
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Callable

from fastapi import Depends, HTTPException

from app.api.security import get_current_user


class SlidingWindowLimiter:
    """Per-process sliding-window limiter. Alag server processes ke beech shared nahi hota."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self.clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> tuple[bool, float]:
        """(allowed, retry_after_seconds)"""
        now = self.clock()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False, self.window - (now - hits[0])
            hits.append(now)
            return True, 0.0


def rate_limited(limiter: SlidingWindowLimiter):
    """Dependency: pehle authenticate (401), phir user-id ke hisaab se limit (429)."""

    def dependency(user: dict = Depends(get_current_user)) -> dict:
        allowed, retry_after = limiter.check(str(user["id"]))
        if not allowed:
            raise HTTPException(429, "Rate limit exceeded. Try again later.",
                                headers={"Retry-After": str(max(1, math.ceil(retry_after)))})
        return user

    return dependency


# Costly endpoints ke liye alag limits (per user, per process)
chat_limit = rate_limited(SlidingWindowLimiter(limit=10, window_seconds=60))
index_limit = rate_limited(SlidingWindowLimiter(limit=5, window_seconds=300))
impact_limit = rate_limited(SlidingWindowLimiter(limit=60, window_seconds=60))
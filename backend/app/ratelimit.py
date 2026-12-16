"""Lightweight per-IP in-memory sliding-window rate limiter."""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import Request


def extract_client_ip(request: Request) -> str:
    """Resolve client IP, honoring reverse-proxy X-Forwarded-For on Koyeb/Render."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by client IP."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - self.window_seconds

        with self._lock:
            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, int(self.window_seconds - (now - bucket[0])) + 1)
                return False, retry_after

            bucket.append(now)

            # Prune idle keys occasionally to bound memory
            if len(self._hits) > 2048:
                stale = [k for k, dq in self._hits.items() if not dq or dq[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)

            return True, 0


info_rate_limiter = SlidingWindowRateLimiter(max_requests=30, window_seconds=60)
download_rate_limiter = SlidingWindowRateLimiter(max_requests=15, window_seconds=60)

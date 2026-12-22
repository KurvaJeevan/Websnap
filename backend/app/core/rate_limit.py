import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class RateLimiter:
    """Simple in-memory sliding window (single-process; swap for Redis if we ever scale out)."""
    def __init__(self, limit: int, window_s: int):
        self.limit, self.window, self.hits = limit, window_s, defaultdict(deque)

    def check(self, key: str):
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many attempts. Please wait and try again.")
        q.append(now)


login_limiter = RateLimiter(limit=10, window_s=60)


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"

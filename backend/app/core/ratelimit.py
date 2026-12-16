import time

from fastapi import Request

from app.core.errors import AppError

# shortcut: per process, fixed window, in memory. Replace with a shared store (Redis) when running more than one worker.
MAX_KEYS = 10_000


class RateLimiter:
    def __init__(self, limit: int, window: float = 60.0):
        self.limit, self.window = limit, window
        self.hits: dict[str, tuple[float, int]] = {}

    def hit(self, key: str) -> None:
        now = time.monotonic()
        start, n = self.hits.get(key, (now, 0))
        if now - start >= self.window:
            start, n = now, 0
        if key not in self.hits and len(self.hits) >= MAX_KEYS:
            self.hits = {k: v for k, v in self.hits.items() if now - v[0] < self.window}
            while len(self.hits) >= MAX_KEYS:  # still full: evict the oldest insertions
                self.hits.pop(next(iter(self.hits)))
        self.hits[key] = (start, n + 1)
        if n + 1 > self.limit:
            raise AppError(429, "rate_limited", "יותר מדי בקשות. נסו שוב בעוד רגע",
                           {"Retry-After": str(max(1, int(start + self.window - now)))})


def client_ip(request: Request) -> str:
    if request.app.state.settings.trust_proxy:
        xff = request.headers.get("x-forwarded-for", "")
        if xff:  # the last entry is the one our own proxy appended; earlier ones are client-controlled
            return xff.split(",")[-1].strip()[:64]
    return request.client.host if request.client else "unknown"


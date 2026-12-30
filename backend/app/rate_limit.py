"""Atomic Redis sliding-window rate limiter with in-memory fallback.

The Lua script performs ZREMRANGEBYSCORE + ZCARD + ZADD atomically, so concurrent
requests cannot race past the limit. When Redis is unavailable (or during local/offline
development and tests) an equivalent lock-protected in-memory deque is used.
"""

import time
from collections import defaultdict, deque
from dataclasses import dataclass
from threading import Lock

import redis

from app.config import settings

LUA_SLIDING_WINDOW = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = math.ceil((tonumber(oldest[2]) + window - now) / 1000)
    if retry_ms < 1 then retry_ms = 1 end
    return {0, retry_ms, count}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window + 1000)
return {1, 0, count + 1}
"""


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class RateLimiter:
    def __init__(
        self,
        *,
        limit: int | None = None,
        window_seconds: int | None = None,
        redis_url: str | None = None,
        redis_client: redis.Redis | None = None,
    ) -> None:
        self.limit = limit if limit is not None else settings.rate_limit_per_minute
        self.window_seconds = window_seconds if window_seconds is not None else settings.rate_limit_window_seconds
        self._redis_url = redis_url or settings.redis_url
        self._redis: redis.Redis | None = redis_client
        self._redis_available = redis_client is not None
        self._lock = Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._script = self._redis.register_script(LUA_SLIDING_WINDOW) if self._redis else None

    def _connect(self) -> bool:
        if self._redis is not None:
            return True
        try:
            client = redis.from_url(
                self._redis_url,
                socket_connect_timeout=settings.rate_limit_redis_timeout_seconds,
                socket_timeout=settings.rate_limit_redis_timeout_seconds,
            )
            client.ping()
        except Exception:
            self._redis = None
            self._script = None
            self._redis_available = False
            return False
        self._redis = client
        self._script = client.register_script(LUA_SLIDING_WINDOW)
        self._redis_available = True
        return True

    def _check_redis(self, identifier: str, now_ms: int) -> RateLimitResult | None:
        if not self._redis_available and not self._connect():
            return None
        assert self._script is not None and self._redis is not None
        try:
            allowed, retry_after, count = self._script(
                keys=[f"wallet:rl:{identifier}"],
                args=[now_ms, self.window_seconds * 1000, self.limit, f"{now_ms}-{id(self)}"],
            )
        except Exception:
            # Fail open to local enforcement so the API keeps working offline.
            self._redis_available = False
            self._redis = None
            self._script = None
            return None
        return RateLimitResult(
            allowed=bool(int(allowed)),
            limit=self.limit,
            remaining=max(0, self.limit - int(count)),
            retry_after=int(retry_after),
        )

    def _check_memory(self, identifier: str, now: float) -> RateLimitResult:
        window_ms = self.window_seconds * 1000
        cutoff = now * 1000 - window_ms
        with self._lock:
            hits = self._hits[identifier]
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= self.limit:
                retry_ms = max(1, int(hits[0] + window_ms - now * 1000) + 1)
                return RateLimitResult(False, self.limit, 0, max(1, (retry_ms + 999) // 1000))
            hits.append(now * 1000)
            return RateLimitResult(True, self.limit, self.limit - len(hits), 0)

    def check(self, identifier: str) -> RateLimitResult:
        now = time.time()
        if self._redis_available or self._redis is not None:
            result = self._check_redis(identifier, int(now * 1000))
            if result is not None:
                return result
        return self._check_memory(identifier, now)

    @property
    def backend(self) -> str:
        return "redis" if self._redis_available else "memory"

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
        self._redis_available = self._redis is not None


rate_limiter = RateLimiter()

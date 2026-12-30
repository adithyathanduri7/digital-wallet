"""Sliding-window rate limiter: atomic Redis Lua script and offline fallback."""

from app.rate_limit import LUA_SLIDING_WINDOW, RateLimiter


class FakeRedis:
    """Captures the Lua script registration to assert atomic Redis usage."""

    def __init__(self) -> None:
        self.registered_scripts: list[str] = []
        self.calls: list[tuple[list[str], list]] = []

    def register_script(self, script: str):
        self.registered_scripts.append(script)

        def runner(*, keys: list[str], args: list):
            self.calls.append((keys, args))
            return (1, 0, len(self.calls))

        return runner


def test_memory_fallback_sliding_window():
    limiter = RateLimiter(limit=3, window_seconds=60)
    limiter._redis_available = False
    limiter._redis = None

    for _ in range(3):
        result = limiter.check("client-a")
        assert result.allowed is True
        assert result.limit == 3
        assert result.remaining >= 0

    blocked = limiter.check("client-a")
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.retry_after >= 1

    # Independent identifiers have separate windows.
    assert limiter.check("client-b").allowed is True
    assert limiter.backend == "memory"


def test_lua_script_is_atomic_and_used():
    fake = FakeRedis()
    limiter = RateLimiter(limit=5, window_seconds=60, redis_client=fake)  # type: ignore[arg-type]
    result = limiter.check("10.0.0.1")

    assert result.allowed is True
    assert limiter.backend == "redis"
    assert fake.registered_scripts == [LUA_SLIDING_WINDOW]
    for token in ("ZREMRANGEBYSCORE", "ZCARD", "ZADD", "PEXPIRE"):
        assert token in LUA_SLIDING_WINDOW
    assert fake.calls[0][0] == ["wallet:rl:10.0.0.1"]


def test_rate_limit_middleware_enforces_limit(client):
    from app.rate_limit import rate_limiter

    original_limit = rate_limiter.limit
    rate_limiter.limit = 5
    try:
        responses = [client.get("/api/v1/accounts") for _ in range(7)]
        assert [r.status_code for r in responses[:5]] == [200] * 5
        assert [r.status_code for r in responses[5:]] == [429, 429]
        assert "Retry-After" in responses[5].headers
        assert responses[0].headers["X-RateLimit-Limit"] == "5"
        assert "X-Request-ID" in responses[0].headers
    finally:
        rate_limiter.limit = original_limit
        rate_limiter.reset()

from redis.asyncio import Redis

from app.errors import too_many_attempts


class LoginRateLimiter:
    def __init__(self, redis: Redis, max_attempts: int, window_seconds: int) -> None:
        self._redis = redis
        self._max = max_attempts
        self._window = window_seconds

    @staticmethod
    def _key(identifier: str) -> str:
        return f"login_failures:{identifier}"

    async def ensure_allowed(self, identifier: str) -> None:
        raw = await self._redis.get(self._key(identifier))
        if raw is not None and int(raw) >= self._max:
            raise too_many_attempts()

    async def register_failure(self, identifier: str) -> None:
        key = self._key(identifier)
        count = await self._redis.incr(key)
        if count == 1:
            await self._redis.expire(key, self._window)

    async def reset(self, identifier: str) -> None:
        await self._redis.delete(self._key(identifier))

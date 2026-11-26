import uuid

from redis.asyncio import Redis

from app.config import Settings


class SessionStore:
    def __init__(self, redis: Redis, settings: Settings) -> None:
        self._redis = redis
        self._ttl = settings.refresh_token_ttl_days * 86400

    @staticmethod
    def _key(session_id: str) -> str:
        return f"session:{session_id}"

    async def create(self) -> tuple[str, str]:
        session_id = uuid.uuid4().hex
        refresh_jti = uuid.uuid4().hex
        await self._redis.set(self._key(session_id), refresh_jti, ex=self._ttl)
        return session_id, refresh_jti

    async def is_active(self, session_id: str) -> bool:
        return await self._redis.exists(self._key(session_id)) == 1

    async def current_refresh_jti(self, session_id: str) -> str | None:
        return await self._redis.get(self._key(session_id))

    async def rotate(self, session_id: str) -> str:
        new_jti = uuid.uuid4().hex
        await self._redis.set(self._key(session_id), new_jti, ex=self._ttl)
        return new_jti

    async def revoke(self, session_id: str) -> None:
        await self._redis.delete(self._key(session_id))

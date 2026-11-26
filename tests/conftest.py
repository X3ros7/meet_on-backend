import os
from collections.abc import AsyncIterator

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite://")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SECRET_KEY", "test-secret-key-test-secret-key-0123456789")

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool, StaticPool

from app.config import Settings, get_settings
from app.db import get_session
from app.main import create_app
from app.models import Base, User, UserRole
from app.redis import get_redis
from app.security import hash_password

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

PASSWORD = "Passw0rdOK"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=TEST_DATABASE_URL or "sqlite+aiosqlite://",
        redis_url="redis://localhost:6379/0",
        secret_key="test-secret-key-test-secret-key-0123456789",
        login_max_attempts=3,
        login_window_seconds=60,
    )


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    if TEST_DATABASE_URL:
        engine = create_async_engine(TEST_DATABASE_URL, poolclass=NullPool)
    else:
        engine = create_async_engine(
            "sqlite+aiosqlite://",
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )

        @event.listens_for(engine.sync_engine, "connect")
        def enable_foreign_keys(dbapi_connection, _record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
def sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.flushall()
    await client.aclose()


@pytest.fixture
async def client(
    settings: Settings,
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
) -> AsyncIterator[AsyncClient]:
    app = create_app(settings)

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = lambda: redis
    app.dependency_overrides[get_settings] = lambda: settings
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test/api") as http:
        yield http


@pytest.fixture
def create_user(sessionmaker: async_sessionmaker[AsyncSession]):
    async def factory(
        email: str,
        *,
        name: str = "Test User",
        password: str = PASSWORD,
        role: UserRole = UserRole.user,
        blocked: bool = False,
    ) -> User:
        async with sessionmaker() as session:
            user = User(
                name=name,
                email=email,
                password_hash=hash_password(password),
                role=role,
                is_blocked=blocked,
                bio="",
            )
            session.add(user)
            await session.commit()
            return user

    return factory


@pytest.fixture
def auth_headers(client: AsyncClient):
    async def factory(email: str, password: str = PASSWORD) -> dict[str, str]:
        response = await client.post("/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200, response.text
        return {"Authorization": f"Bearer {response.json()['token']}"}

    return factory


@pytest.fixture
async def alice(create_user) -> User:
    return await create_user("alice@example.com", name="Alice Smith")


@pytest.fixture
async def bob(create_user) -> User:
    return await create_user("bob@example.com", name="Bob Jones")


@pytest.fixture
async def admin(create_user) -> User:
    return await create_user("admin@example.com", name="Admin Root", role=UserRole.admin)

import asyncio
from datetime import timedelta

import fakeredis.aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.db import create_sessionmaker
from app.models import (
    Base,
    CalendarEvent,
    Notification,
    NotificationChannel,
    NotificationStatus,
    User,
)
from app.models.base import utcnow
from app.security import hash_password
from app.worker import run


async def test_worker_loop_delivers_due_notifications_and_stops(tmp_path, monkeypatch):
    url = f"sqlite+aiosqlite:///{tmp_path / 'worker.db'}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    sessionmaker = create_sessionmaker(engine)
    async with sessionmaker() as session:
        user = User(
            name="Worker User", email="w@example.com", password_hash=hash_password("Passw0rdOK")
        )
        session.add(user)
        await session.flush()
        event = CalendarEvent(
            owner_id=user.id,
            title="Due soon",
            start_at=utcnow() + timedelta(minutes=10),
            end_at=utcnow() + timedelta(minutes=70),
        )
        session.add(event)
        await session.flush()
        session.add(
            Notification(
                user_id=user.id,
                event_id=event.id,
                channel=NotificationChannel.email,
                scheduled_at=utcnow() - timedelta(minutes=1),
            )
        )
        await session.commit()

    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("app.worker.create_redis", lambda _: fake)
    settings = Settings(
        _env_file=None,
        database_url=url,
        redis_url="redis://unused",
        secret_key="test-secret-key-test-secret-key-0123456789",
        worker_poll_interval_seconds=1,
    )

    stop = asyncio.Event()
    task = asyncio.create_task(run(settings, stop))
    try:
        for _ in range(50):
            async with sessionmaker() as session:
                row = (await session.execute(select(Notification))).scalar_one()
            if row.status == NotificationStatus.sent:
                break
            await asyncio.sleep(0.1)
    finally:
        stop.set()
        await asyncio.wait_for(task, timeout=5)

    assert row.status == NotificationStatus.sent
    await engine.dispose()

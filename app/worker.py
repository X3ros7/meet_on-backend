import asyncio
import contextlib
import logging
import signal

from app.config import Settings, get_settings
from app.db import create_engine, create_sessionmaker
from app.notifications.dispatcher import process_due
from app.notifications.factory import build_senders
from app.redis import create_redis

logger = logging.getLogger("meeton.worker")


async def run(settings: Settings, stop: asyncio.Event) -> None:
    engine = create_engine(settings.database_url)
    sessionmaker = create_sessionmaker(engine)
    redis = create_redis(settings.redis_url)
    senders = build_senders(settings)
    logger.info(
        "worker started (email=%s, sms=%s, poll=%ss)",
        settings.email_backend,
        settings.sms_backend,
        settings.worker_poll_interval_seconds,
    )
    try:
        while not stop.is_set():
            processed = 0
            try:
                processed = await process_due(sessionmaker, senders, redis, settings)
            except Exception:
                logger.exception("notification cycle failed")
            if processed >= settings.worker_batch_size:
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_interval_seconds)
    finally:
        await redis.aclose()
        await engine.dispose()
        logger.info("worker stopped")


async def amain() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await run(get_settings(), stop)


def main() -> None:
    asyncio.run(amain())


if __name__ == "__main__":
    main()

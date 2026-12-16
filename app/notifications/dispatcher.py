import logging
from datetime import datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models import (
    CalendarEvent,
    Notification,
    NotificationChannel,
    NotificationStatus,
    User,
)
from app.models.base import utcnow
from app.notifications.base import Senders
from app.notifications.templates import render_email, render_sms

logger = logging.getLogger("meeton.notifications")


async def _claim_next(session: AsyncSession, now: datetime) -> Notification | None:
    stmt = (
        select(Notification)
        .where(
            Notification.status == NotificationStatus.pending,
            Notification.scheduled_at <= now,
        )
        .order_by(Notification.scheduled_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def _sms_quota_exceeded(redis: Redis, user: User, now: datetime, limit: int) -> bool:
    key = f"sms_sent:{user.id}:{now.date().isoformat()}"
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, 172800)
    return count > limit


def _finish(
    notification: Notification, status: NotificationStatus, reason: str | None = None
) -> None:
    notification.status = status
    notification.last_error = reason


async def _deliver(
    notification: Notification,
    user: User,
    event: CalendarEvent,
    senders: Senders,
    settings: Settings,
) -> None:
    if notification.channel == NotificationChannel.email:
        message = render_email(user, event, settings.app_name)
        await senders.email.send(to=user.email, subject=message.subject, body=message.body)
    else:
        assert user.phone is not None
        await senders.sms.send(to=user.phone, body=render_sms(user, event, settings.app_name))


async def _handle(
    session: AsyncSession,
    notification: Notification,
    senders: Senders,
    redis: Redis,
    settings: Settings,
    now: datetime,
) -> None:
    user = await session.get(User, notification.user_id)
    event = await session.get(CalendarEvent, notification.event_id)
    channel = notification.channel

    if user is None or event is None or user.is_blocked:
        _finish(notification, NotificationStatus.cancelled, "recipient or event is gone")
        return
    if (channel == NotificationChannel.email and not user.notify_email) or (
        channel == NotificationChannel.sms and not user.notify_sms
    ):
        _finish(notification, NotificationStatus.cancelled, "channel disabled by user")
        return
    if channel == NotificationChannel.sms and not user.phone:
        _finish(notification, NotificationStatus.skipped, "no phone number")
        return
    if event.end_at <= now:
        _finish(notification, NotificationStatus.skipped, "event already finished")
        return
    if channel == NotificationChannel.sms and await _sms_quota_exceeded(
        redis, user, now, settings.sms_daily_limit
    ):
        _finish(notification, NotificationStatus.skipped, "daily SMS limit reached")
        return

    notification.attempts += 1
    try:
        await _deliver(notification, user, event, senders, settings)
    except Exception as exc:
        logger.warning(
            "notification %s via %s failed (attempt %s): %s",
            notification.id,
            channel,
            notification.attempts,
            exc,
        )
        notification.last_error = str(exc)[:500]
        if notification.attempts >= settings.notification_max_attempts:
            notification.status = NotificationStatus.failed
        else:
            notification.scheduled_at = now + timedelta(minutes=2**notification.attempts)
        return
    notification.status = NotificationStatus.sent
    notification.sent_at = now
    notification.last_error = None


async def process_due(
    sessionmaker: async_sessionmaker[AsyncSession],
    senders: Senders,
    redis: Redis,
    settings: Settings,
    now: datetime | None = None,
) -> int:
    processed = 0
    while processed < settings.worker_batch_size:
        moment = now or utcnow()
        async with sessionmaker() as session:
            notification = await _claim_next(session, moment)
            if notification is None:
                break
            await _handle(session, notification, senders, redis, settings, moment)
            await session.commit()
        processed += 1
    return processed

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import phone_required
from app.models import (
    CalendarEvent,
    Notification,
    NotificationChannel,
    NotificationStatus,
    User,
)
from app.models.base import utcnow
from app.schemas.notification import NotificationSettingsUpdate

_REVIVABLE = {
    NotificationStatus.pending,
    NotificationStatus.cancelled,
    NotificationStatus.skipped,
    NotificationStatus.failed,
}


def plan_send_time(event_start: datetime, lead_minutes: int, now: datetime) -> datetime | None:
    if event_start <= now:
        return None
    return max(event_start - timedelta(minutes=lead_minutes), now)


def enabled_channels(user: User) -> set[NotificationChannel]:
    channels: set[NotificationChannel] = set()
    if user.notify_email:
        channels.add(NotificationChannel.email)
    if user.notify_sms and user.phone:
        channels.add(NotificationChannel.sms)
    return channels


def schedule_for_event(
    session: AsyncSession, user: User, event: CalendarEvent, now: datetime | None = None
) -> list[Notification]:
    send_at = plan_send_time(event.start_at, user.reminder_minutes, now or utcnow())
    if send_at is None:
        return []
    created = [
        Notification(
            user_id=user.id,
            event_id=event.id,
            channel=channel,
            scheduled_at=send_at,
            status=NotificationStatus.pending,
            attempts=0,
        )
        for channel in sorted(enabled_channels(user))
    ]
    session.add_all(created)
    return created


async def reschedule_for_user(
    session: AsyncSession, user: User, now: datetime | None = None
) -> None:
    moment = now or utcnow()
    events = list(
        (
            await session.execute(
                select(CalendarEvent).where(
                    CalendarEvent.owner_id == user.id, CalendarEvent.start_at > moment
                )
            )
        ).scalars()
    )
    if not events:
        return
    rows = (
        await session.execute(
            select(Notification).where(Notification.event_id.in_([e.id for e in events]))
        )
    ).scalars()
    existing = {(n.event_id, n.channel): n for n in rows}
    desired = enabled_channels(user)

    for event in events:
        send_at = plan_send_time(event.start_at, user.reminder_minutes, moment)
        if send_at is None:
            continue
        for channel in NotificationChannel:
            current = existing.get((event.id, channel))
            if channel in desired:
                if current is None:
                    session.add(
                        Notification(
                            user_id=user.id,
                            event_id=event.id,
                            channel=channel,
                            scheduled_at=send_at,
                            status=NotificationStatus.pending,
                            attempts=0,
                        )
                    )
                elif current.status in _REVIVABLE:
                    current.scheduled_at = send_at
                    current.status = NotificationStatus.pending
                    current.attempts = 0
                    current.last_error = None
            elif current is not None and current.status == NotificationStatus.pending:
                current.status = NotificationStatus.cancelled


async def update_settings(
    session: AsyncSession, user: User, data: NotificationSettingsUpdate
) -> User:
    provided = data.model_fields_set
    if "phone" in provided:
        user.phone = data.phone
        if data.phone is None and data.notify_sms is None:
            user.notify_sms = False
    if data.notify_email is not None:
        user.notify_email = data.notify_email
    if data.notify_sms is not None:
        user.notify_sms = data.notify_sms
    if data.reminder_minutes is not None:
        user.reminder_minutes = data.reminder_minutes
    if data.locale is not None:
        user.locale = data.locale
    if data.timezone is not None:
        user.timezone = data.timezone
    if user.notify_sms and not user.phone:
        await session.rollback()
        raise phone_required()
    await reschedule_for_user(session, user)
    await session.commit()
    return user

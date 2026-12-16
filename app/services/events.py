import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import end_before_start, event_not_found, forbidden, user_not_found
from app.models import CalendarEvent, User
from app.schemas.event import EventCreate
from app.services import notifications as notifications_service


def _ensure_access(actor: User, owner_id: uuid.UUID) -> None:
    if owner_id != actor.id and not actor.is_admin:
        raise forbidden()


async def list_events(
    session: AsyncSession, actor: User, owner_id: uuid.UUID | None
) -> list[CalendarEvent]:
    target = owner_id or actor.id
    _ensure_access(actor, target)
    stmt = (
        select(CalendarEvent)
        .where(CalendarEvent.owner_id == target)
        .order_by(CalendarEvent.start_at, CalendarEvent.created_at)
    )
    return list((await session.execute(stmt)).scalars())


async def create_event(session: AsyncSession, actor: User, data: EventCreate) -> CalendarEvent:
    owner_id = data.owner_id or actor.id
    _ensure_access(actor, owner_id)
    if data.end <= data.start:
        raise end_before_start()
    owner = actor if owner_id == actor.id else await session.get(User, owner_id)
    if owner is None:
        raise user_not_found()
    event = CalendarEvent(
        owner_id=owner_id,
        title=data.title,
        description=data.description,
        start_at=data.start,
        end_at=data.end,
    )
    session.add(event)
    await session.flush()
    notifications_service.schedule_for_event(session, owner, event)
    await session.commit()
    return event


async def delete_event(session: AsyncSession, actor: User, event_id: uuid.UUID) -> None:
    event = await session.get(CalendarEvent, event_id)
    if event is None:
        raise event_not_found()
    _ensure_access(actor, event.owner_id)
    await session.delete(event)
    await session.commit()

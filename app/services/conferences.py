import uuid
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import (
    conference_ended,
    conference_not_found,
    conference_not_started,
    end_before_start,
    forbidden,
)
from app.models import Conference, ConferenceParticipant, ConferenceStatus, User
from app.models.base import utcnow
from app.schemas.conference import ConferenceCreate


async def sync_statuses(session: AsyncSession, now: datetime | None = None) -> None:
    moment = now or utcnow()
    await session.execute(
        update(Conference)
        .where(Conference.status == ConferenceStatus.scheduled, Conference.start_at <= moment)
        .values(status=ConferenceStatus.live)
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        update(Conference)
        .where(
            Conference.status == ConferenceStatus.live,
            Conference.end_at.is_not(None),
            Conference.end_at <= moment,
        )
        .values(status=ConferenceStatus.ended)
        .execution_options(synchronize_session=False)
    )
    await session.commit()


async def _load(session: AsyncSession, conference_id: uuid.UUID) -> Conference:
    stmt = (
        select(Conference)
        .where(Conference.id == conference_id)
        .execution_options(populate_existing=True)
    )
    conference = (await session.execute(stmt)).unique().scalar_one_or_none()
    if conference is None:
        raise conference_not_found()
    return conference


async def list_conferences(session: AsyncSession) -> list[Conference]:
    await sync_statuses(session)
    stmt = (
        select(Conference)
        .order_by(Conference.start_at, Conference.created_at)
        .execution_options(populate_existing=True)
    )
    return list((await session.execute(stmt)).unique().scalars())


async def create_conference(
    session: AsyncSession, host: User, data: ConferenceCreate
) -> Conference:
    now = utcnow()
    start_at = data.start_at or now
    is_instant = start_at <= now
    if data.end_at is not None and data.end_at <= start_at:
        raise end_before_start()

    if data.end_at is not None and data.end_at <= now:
        status = ConferenceStatus.ended
    elif is_instant:
        status = ConferenceStatus.live
    else:
        status = ConferenceStatus.scheduled

    conference = Conference(
        title=data.title,
        description=data.description,
        host_id=host.id,
        start_at=start_at,
        end_at=data.end_at,
        status=status,
        reminder_enabled=(not is_instant) and data.reminder_enabled,
    )
    session.add(conference)
    await session.commit()
    return await _load(session, conference.id)


async def join(session: AsyncSession, conference_id: uuid.UUID, user: User) -> Conference:
    await sync_statuses(session)
    conference = await _load(session, conference_id)
    if conference.status == ConferenceStatus.ended:
        raise conference_ended()
    if conference.status != ConferenceStatus.live:
        raise conference_not_started()
    if user.id in conference.participant_ids:
        return conference
    session.add(ConferenceParticipant(conference_id=conference.id, user_id=user.id))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
    return await _load(session, conference_id)


async def leave(session: AsyncSession, conference_id: uuid.UUID, user: User) -> Conference:
    await sync_statuses(session)
    await _load(session, conference_id)
    await session.execute(
        delete(ConferenceParticipant).where(
            ConferenceParticipant.conference_id == conference_id,
            ConferenceParticipant.user_id == user.id,
        )
    )
    await session.commit()
    return await _load(session, conference_id)


async def update_conference(
    session: AsyncSession,
    conference_id: uuid.UUID,
    actor: User,
    *,
    reminder_enabled: bool | None,
) -> Conference:
    await sync_statuses(session)
    conference = await _load(session, conference_id)
    if conference.host_id != actor.id and not actor.is_admin:
        raise forbidden()
    if reminder_enabled is not None:
        conference.reminder_enabled = reminder_enabled
        await session.commit()
    return conference


async def delete_conference(session: AsyncSession, conference_id: uuid.UUID, actor: User) -> None:
    conference = await _load(session, conference_id)
    if conference.host_id != actor.id and not actor.is_admin:
        raise forbidden()
    await session.delete(conference)
    await session.commit()

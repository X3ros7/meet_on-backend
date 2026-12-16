import logging
import uuid
from datetime import datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.errors import (
    conference_ended,
    conference_not_found,
    conference_not_started,
    end_before_start,
    forbidden,
    livekit_not_configured,
)
from app.livekit.client import LiveKitClient, LiveKitError
from app.livekit.tokens import conference_id_from_room, create_access_token, room_name
from app.models import Conference, ConferenceParticipant, ConferenceStatus, User
from app.models.base import utcnow
from app.schemas.conference import ConferenceCreate, LiveKitTokenOut

logger = logging.getLogger(__name__)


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


async def _close_room(livekit: LiveKitClient, conference_id: uuid.UUID) -> None:
    try:
        await livekit.delete_room(room_name(conference_id))
    except LiveKitError:
        logger.warning("Could not close LiveKit room for conference %s", conference_id)


async def delete_conference(
    session: AsyncSession, livekit: LiveKitClient, conference_id: uuid.UUID, actor: User
) -> None:
    conference = await _load(session, conference_id)
    if conference.host_id != actor.id and not actor.is_admin:
        raise forbidden()
    await session.delete(conference)
    await session.commit()
    await _close_room(livekit, conference_id)


async def end_conference(
    session: AsyncSession, livekit: LiveKitClient, conference_id: uuid.UUID, actor: User
) -> Conference:
    await sync_statuses(session)
    conference = await _load(session, conference_id)
    if conference.host_id != actor.id and not actor.is_admin:
        raise forbidden()
    if conference.status != ConferenceStatus.ended:
        now = utcnow()
        conference.status = ConferenceStatus.ended
        if conference.end_at is None or conference.end_at > now:
            conference.end_at = max(now, conference.start_at)
        await session.commit()
    await _close_room(livekit, conference_id)
    return await _load(session, conference_id)


async def issue_livekit_token(
    session: AsyncSession, settings: Settings, conference_id: uuid.UUID, user: User
) -> LiveKitTokenOut:
    if not settings.livekit_enabled:
        raise livekit_not_configured()
    await sync_statuses(session)
    conference = await _load(session, conference_id)
    if conference.status == ConferenceStatus.ended:
        raise conference_ended()
    if conference.status != ConferenceStatus.live:
        raise conference_not_started()
    now = utcnow()
    ttl = settings.livekit_token_ttl_seconds
    if conference.end_at is not None:
        ttl = min(ttl, max(60, int((conference.end_at - now).total_seconds())))
    room = room_name(conference.id)
    identity = str(user.id)
    token = create_access_token(
        settings,
        identity=identity,
        name=user.name,
        room=room,
        room_admin=conference.host_id == user.id or user.is_admin,
        ttl_seconds=ttl,
        now=now,
    )
    return LiveKitTokenOut(
        token=token,
        url=settings.livekit_url or "",
        room_name=room,
        identity=identity,
        expires_at=now + timedelta(seconds=ttl),
    )


async def apply_livekit_event(session: AsyncSession, payload: dict) -> None:
    event_name = payload.get("event")
    room = (payload.get("room") or {}).get("name") or ""
    conference_id = conference_id_from_room(room)
    if conference_id is None:
        return
    if event_name == "room_finished":
        await session.execute(
            delete(ConferenceParticipant).where(
                ConferenceParticipant.conference_id == conference_id
            )
        )
        await session.commit()
        return
    identity = (payload.get("participant") or {}).get("identity") or ""
    try:
        user_id = uuid.UUID(identity)
    except ValueError:
        return
    if event_name == "participant_joined":
        conference = (
            await session.execute(select(Conference.id).where(Conference.id == conference_id))
        ).scalar_one_or_none()
        user = (
            await session.execute(select(User.id).where(User.id == user_id))
        ).scalar_one_or_none()
        if conference is None or user is None:
            return
        already = (
            await session.execute(
                select(ConferenceParticipant.user_id).where(
                    ConferenceParticipant.conference_id == conference_id,
                    ConferenceParticipant.user_id == user_id,
                )
            )
        ).scalar_one_or_none()
        if already is not None:
            return
        session.add(ConferenceParticipant(conference_id=conference_id, user_id=user_id))
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
    elif event_name == "participant_left":
        await session.execute(
            delete(ConferenceParticipant).where(
                ConferenceParticipant.conference_id == conference_id,
                ConferenceParticipant.user_id == user_id,
            )
        )
        await session.commit()

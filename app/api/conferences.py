import uuid

from fastapi import APIRouter, Depends, Response, status

from app.deps import CurrentUser, LiveKitDep, SessionDep, SettingsDep, get_current_user
from app.schemas.conference import (
    ConferenceCreate,
    ConferenceOut,
    ConferenceUpdate,
    LiveKitTokenOut,
)
from app.services import conferences as conferences_service

router = APIRouter(
    prefix="/conferences", tags=["conferences"], dependencies=[Depends(get_current_user)]
)


@router.get("", response_model=list[ConferenceOut])
async def list_conferences(session: SessionDep) -> list[ConferenceOut]:
    items = await conferences_service.list_conferences(session)
    return [ConferenceOut.model_validate(c) for c in items]


@router.post("", response_model=ConferenceOut, status_code=status.HTTP_201_CREATED)
async def create_conference(
    body: ConferenceCreate, user: CurrentUser, session: SessionDep
) -> ConferenceOut:
    conference = await conferences_service.create_conference(session, user, body)
    return ConferenceOut.model_validate(conference)


@router.post("/{conference_id}/join", response_model=ConferenceOut)
async def join_conference(
    conference_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> ConferenceOut:
    conference = await conferences_service.join(session, conference_id, user)
    return ConferenceOut.model_validate(conference)


@router.post("/{conference_id}/leave", response_model=ConferenceOut)
async def leave_conference(
    conference_id: uuid.UUID, user: CurrentUser, session: SessionDep
) -> ConferenceOut:
    conference = await conferences_service.leave(session, conference_id, user)
    return ConferenceOut.model_validate(conference)


@router.post("/{conference_id}/token", response_model=LiveKitTokenOut)
async def conference_token(
    conference_id: uuid.UUID, user: CurrentUser, session: SessionDep, settings: SettingsDep
) -> LiveKitTokenOut:
    return await conferences_service.issue_livekit_token(session, settings, conference_id, user)


@router.post("/{conference_id}/end", response_model=ConferenceOut)
async def end_conference(
    conference_id: uuid.UUID, user: CurrentUser, session: SessionDep, livekit: LiveKitDep
) -> ConferenceOut:
    conference = await conferences_service.end_conference(session, livekit, conference_id, user)
    return ConferenceOut.model_validate(conference)


@router.patch("/{conference_id}", response_model=ConferenceOut)
async def update_conference(
    conference_id: uuid.UUID, body: ConferenceUpdate, user: CurrentUser, session: SessionDep
) -> ConferenceOut:
    conference = await conferences_service.update_conference(
        session, conference_id, user, reminder_enabled=body.reminder_enabled
    )
    return ConferenceOut.model_validate(conference)


@router.delete("/{conference_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conference(
    conference_id: uuid.UUID, user: CurrentUser, session: SessionDep, livekit: LiveKitDep
) -> Response:
    await conferences_service.delete_conference(session, livekit, conference_id, user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

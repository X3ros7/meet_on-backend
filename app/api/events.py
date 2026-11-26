import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.deps import CurrentUser, SessionDep
from app.schemas.event import EventCreate, EventOut
from app.services import events as events_service

router = APIRouter(prefix="/events", tags=["events"])


@router.get("", response_model=list[EventOut])
async def list_events(
    user: CurrentUser,
    session: SessionDep,
    user_id: Annotated[uuid.UUID | None, Query(alias="userId")] = None,
) -> list[EventOut]:
    items = await events_service.list_events(session, user, user_id)
    return [EventOut.model_validate(e) for e in items]


@router.post("", response_model=EventOut, status_code=status.HTTP_201_CREATED)
async def create_event(body: EventCreate, user: CurrentUser, session: SessionDep) -> EventOut:
    event = await events_service.create_event(session, user, body)
    return EventOut.model_validate(event)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event(event_id: uuid.UUID, user: CurrentUser, session: SessionDep) -> Response:
    await events_service.delete_event(session, user, event_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

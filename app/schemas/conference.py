import uuid
from datetime import datetime
from typing import Annotated

from pydantic import StringConstraints

from app.models.conference import ConferenceStatus
from app.schemas.common import CamelModel, UtcDatetime

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


class ConferenceOut(CamelModel):
    id: uuid.UUID
    title: str
    description: str
    host_id: uuid.UUID
    host_name: str
    start_at: datetime
    end_at: datetime | None
    status: ConferenceStatus
    participant_ids: list[uuid.UUID]
    reminder_enabled: bool


class ConferenceCreate(CamelModel):
    title: Title
    description: Description = ""
    start_at: UtcDatetime | None = None
    end_at: UtcDatetime | None = None
    reminder_enabled: bool = False


class ConferenceUpdate(CamelModel):
    reminder_enabled: bool | None = None


class LiveKitTokenOut(CamelModel):
    token: str
    url: str
    room_name: str
    identity: str
    expires_at: datetime

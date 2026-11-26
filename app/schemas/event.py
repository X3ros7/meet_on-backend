import uuid
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from app.schemas.common import CamelModel, UtcDatetime

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)]


class EventOut(CamelModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    title: str
    description: str
    start: datetime = Field(validation_alias="start_at", serialization_alias="start")
    end: datetime = Field(validation_alias="end_at", serialization_alias="end")


class EventCreate(CamelModel):
    owner_id: uuid.UUID | None = None
    title: Title
    description: Description = ""
    start: UtcDatetime
    end: UtcDatetime

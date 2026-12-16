import re
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BeforeValidator, Field, StringConstraints

from app.schemas.common import CamelModel

_PHONE_SEPARATORS = re.compile(r"[\s\-()]")


def _normalize_phone(value: object) -> object:
    if isinstance(value, str):
        return _PHONE_SEPARATORS.sub("", value)
    return value


def _check_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError("Unknown timezone") from None
    return value


Phone = Annotated[
    str,
    BeforeValidator(_normalize_phone),
    StringConstraints(pattern=r"^\+[1-9]\d{7,14}$"),
]
Timezone = Annotated[str, StringConstraints(max_length=64), AfterValidator(_check_timezone)]
Locale = Literal["uk", "en"]
ReminderMinutes = Annotated[int, Field(ge=1, le=10080)]


class NotificationSettingsOut(CamelModel):
    phone: str | None
    notify_email: bool
    notify_sms: bool
    reminder_minutes: int
    locale: str
    timezone: str


class NotificationSettingsUpdate(CamelModel):
    phone: Phone | None = None
    notify_email: bool | None = None
    notify_sms: bool | None = None
    reminder_minutes: ReminderMinutes | None = None
    locale: Locale | None = None
    timezone: Timezone | None = None

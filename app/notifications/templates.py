from dataclasses import dataclass
from zoneinfo import ZoneInfo

from app.models import CalendarEvent, User

_TEXTS = {
    "uk": {
        "subject": "Нагадування: {title} о {time}",
        "greeting": "Привіт, {name}!",
        "lead": "Нагадуємо про подію у вашому календарі:",
        "when": "Коли: {date}, {start} – {end} ({tz})",
        "description": "Опис: {description}",
        "footer": (
            "Це автоматичне повідомлення {app}. "
            "Керувати нагадуваннями можна в налаштуваннях профілю."
        ),
        "sms": "{app}: {title} {date} о {start} ({tz})",
    },
    "en": {
        "subject": "Reminder: {title} at {time}",
        "greeting": "Hi {name}!",
        "lead": "A reminder about an event in your calendar:",
        "when": "When: {date}, {start} – {end} ({tz})",
        "description": "Description: {description}",
        "footer": (
            "This is an automated message from {app}. "
            "You can manage reminders in your profile settings."
        ),
        "sms": "{app}: {title} on {date} at {start} ({tz})",
    },
}


@dataclass(frozen=True)
class RenderedMessage:
    subject: str
    body: str


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo("UTC")


def _context(user: User, event: CalendarEvent, app_name: str) -> dict[str, str]:
    zone = _zone(user.timezone)
    start = event.start_at.astimezone(zone)
    end = event.end_at.astimezone(zone)
    return {
        "app": app_name,
        "name": user.name,
        "title": event.title,
        "description": event.description,
        "date": start.strftime("%d.%m.%Y"),
        "start": start.strftime("%H:%M"),
        "end": end.strftime("%H:%M"),
        "time": start.strftime("%H:%M"),
        "tz": zone.key,
    }


def _texts(user: User) -> dict[str, str]:
    return _TEXTS.get(user.locale, _TEXTS["uk"])


def render_email(user: User, event: CalendarEvent, app_name: str) -> RenderedMessage:
    texts = _texts(user)
    ctx = _context(user, event, app_name)
    lines = [
        texts["greeting"].format(**ctx),
        "",
        texts["lead"],
        "",
        ctx["title"],
        texts["when"].format(**ctx),
    ]
    if event.description:
        lines.append(texts["description"].format(**ctx))
    lines += ["", texts["footer"].format(**ctx)]
    return RenderedMessage(subject=texts["subject"].format(**ctx), body="\n".join(lines))


def render_sms(user: User, event: CalendarEvent, app_name: str) -> str:
    return _texts(user)["sms"].format(**_context(user, event, app_name))

from datetime import UTC, datetime

from app.models import CalendarEvent, User
from app.notifications.templates import render_email, render_sms


def _user(**overrides) -> User:
    values = {
        "name": "Олена",
        "email": "olena@example.com",
        "locale": "uk",
        "timezone": "Europe/Kyiv",
    }
    values.update(overrides)
    return User(**values)


def _event(**overrides) -> CalendarEvent:
    values = {
        "title": "Захист лабораторної",
        "description": "Аудиторія 214",
        "start_at": datetime(2030, 1, 15, 10, 0, tzinfo=UTC),
        "end_at": datetime(2030, 1, 15, 11, 30, tzinfo=UTC),
    }
    values.update(overrides)
    return CalendarEvent(**values)


def test_email_uk_uses_user_timezone():
    message = render_email(_user(), _event(), "MeetOn")
    assert message.subject == "Нагадування: Захист лабораторної о 12:00"
    assert "Привіт, Олена!" in message.body
    assert "15.01.2030, 12:00 – 13:30 (Europe/Kyiv)" in message.body
    assert "Опис: Аудиторія 214" in message.body
    assert "MeetOn" in message.body


def test_email_en():
    message = render_email(_user(locale="en", name="Olena"), _event(title="Defense"), "MeetOn")
    assert message.subject == "Reminder: Defense at 12:00"
    assert "Hi Olena!" in message.body
    assert "When: 15.01.2030, 12:00 – 13:30 (Europe/Kyiv)" in message.body


def test_email_without_description_omits_the_line():
    message = render_email(_user(), _event(description=""), "MeetOn")
    assert "Опис:" not in message.body


def test_sms_is_short_and_localized():
    text = render_sms(_user(), _event(), "MeetOn")
    assert text == "MeetOn: Захист лабораторної 15.01.2030 о 12:00 (Europe/Kyiv)"
    assert len(text) <= 160


def test_sms_en():
    text = render_sms(_user(locale="en"), _event(title="Defense"), "MeetOn")
    assert text == "MeetOn: Defense on 15.01.2030 at 12:00 (Europe/Kyiv)"


def test_unknown_timezone_and_locale_fall_back():
    user = _user(timezone="Nowhere/Land", locale="de")
    message = render_email(user, _event(), "MeetOn")
    assert message.subject == "Нагадування: Захист лабораторної о 10:00"
    assert "(UTC)" in message.body


def test_braces_in_user_content_are_not_interpreted():
    message = render_email(_user(), _event(title="Plan {name} {0}"), "MeetOn")
    assert "Plan {name} {0}" in message.body

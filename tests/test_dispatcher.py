from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models import Notification, NotificationStatus, User
from app.models.base import utcnow
from app.notifications.base import DeliveryError, Senders
from app.notifications.dispatcher import process_due

SETTINGS_URL = "/users/me/notification-settings"


class RecordingEmail:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.fail = fail

    async def send(self, *, to: str, subject: str, body: str) -> None:
        if self.fail:
            raise DeliveryError("smtp down")
        self.sent.append({"to": to, "subject": subject, "body": body})


class RecordingSms:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[dict] = []
        self.fail = fail

    async def send(self, *, to: str, body: str) -> None:
        if self.fail:
            raise DeliveryError("sms down")
        self.sent.append({"to": to, "body": body})


@pytest.fixture
def email() -> RecordingEmail:
    return RecordingEmail()


@pytest.fixture
def sms() -> RecordingSms:
    return RecordingSms()


@pytest.fixture
def senders(email, sms) -> Senders:
    return Senders(email=email, sms=sms)


async def _event(
    client: AsyncClient, headers, *, hours: float = 1, title: str = "Planning"
) -> dict:
    start = utcnow() + timedelta(hours=hours)
    response = await client.post(
        "/events",
        json={
            "title": title,
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    assert response.status_code == 201
    return response.json()


async def _rows(sessionmaker) -> list[Notification]:
    async with sessionmaker() as session:
        return list((await session.execute(select(Notification))).scalars())


async def _due_time(sessionmaker):
    return max(row.scheduled_at for row in await _rows(sessionmaker)) + timedelta(minutes=1)


async def _enable_sms(client, headers) -> None:
    response = await client.patch(
        SETTINGS_URL, json={"phone": "+380671234567", "notifySms": True}, headers=headers
    )
    assert response.status_code == 200


async def test_due_email_is_sent_and_marked(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    await _event(client, await auth_headers(alice.email), title="Planning")
    now = await _due_time(sessionmaker)
    assert await process_due(sessionmaker, senders, redis, settings, now) == 1
    assert len(email.sent) == 1
    assert email.sent[0]["to"] == alice.email
    assert "Planning" in email.sent[0]["subject"]
    row = (await _rows(sessionmaker))[0]
    assert row.status == NotificationStatus.sent
    assert row.sent_at == now
    assert row.attempts == 1
    assert row.last_error is None


async def test_sent_notification_is_not_sent_twice(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    await _event(client, await auth_headers(alice.email))
    now = await _due_time(sessionmaker)
    await process_due(sessionmaker, senders, redis, settings, now)
    assert await process_due(sessionmaker, senders, redis, settings, now) == 0
    assert len(email.sent) == 1


async def test_not_yet_due_notification_is_left_alone(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    await _event(client, await auth_headers(alice.email), hours=5)
    now = utcnow()
    assert await process_due(sessionmaker, senders, redis, settings, now) == 0
    assert email.sent == []
    assert (await _rows(sessionmaker))[0].status == NotificationStatus.pending


async def test_sms_and_email_are_both_delivered(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email, sms
):
    headers = await auth_headers(alice.email)
    await _enable_sms(client, headers)
    await _event(client, headers, title="Standup")
    now = await _due_time(sessionmaker)
    assert await process_due(sessionmaker, senders, redis, settings, now) == 2
    assert len(email.sent) == 1
    assert sms.sent[0]["to"] == "+380671234567"
    assert "Standup" in sms.sent[0]["body"]
    assert {r.status for r in await _rows(sessionmaker)} == {NotificationStatus.sent}


async def test_failed_delivery_is_retried_with_backoff_then_marked_failed(
    client, alice, auth_headers, sessionmaker, redis, settings
):
    settings = settings.model_copy(update={"notification_max_attempts": 3})
    failing = Senders(email=RecordingEmail(fail=True), sms=RecordingSms())
    await _event(client, await auth_headers(alice.email))
    now = await _due_time(sessionmaker)

    assert await process_due(sessionmaker, failing, redis, settings, now) == 1
    row = (await _rows(sessionmaker))[0]
    assert (row.status, row.attempts) == (NotificationStatus.pending, 1)
    assert row.scheduled_at == now + timedelta(minutes=2)
    assert "smtp down" in row.last_error

    assert await process_due(sessionmaker, failing, redis, settings, now) == 0

    later = now + timedelta(minutes=3)
    await process_due(sessionmaker, failing, redis, settings, later)
    row = (await _rows(sessionmaker))[0]
    assert (row.status, row.attempts) == (NotificationStatus.pending, 2)
    assert row.scheduled_at == later + timedelta(minutes=4)

    final = later + timedelta(minutes=5)
    await process_due(sessionmaker, failing, redis, settings, final)
    row = (await _rows(sessionmaker))[0]
    assert (row.status, row.attempts) == (NotificationStatus.failed, 3)
    assert await process_due(sessionmaker, failing, redis, settings, final + timedelta(days=1)) == 0


async def test_retry_succeeds_after_transient_failure(
    client, alice, auth_headers, sessionmaker, redis, settings, sms
):
    flaky = RecordingEmail(fail=True)
    senders = Senders(email=flaky, sms=sms)
    await _event(client, await auth_headers(alice.email))
    now = await _due_time(sessionmaker)
    await process_due(sessionmaker, senders, redis, settings, now)
    flaky.fail = False
    await process_due(sessionmaker, senders, redis, settings, now + timedelta(minutes=3))
    row = (await _rows(sessionmaker))[0]
    assert row.status == NotificationStatus.sent
    assert row.attempts == 2
    assert row.last_error is None
    assert len(flaky.sent) == 1


async def test_one_failing_channel_does_not_block_the_other(
    client, alice, auth_headers, sessionmaker, redis, settings, email
):
    headers = await auth_headers(alice.email)
    await _enable_sms(client, headers)
    await _event(client, headers)
    senders = Senders(email=email, sms=RecordingSms(fail=True))
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    statuses = {r.channel.value: r.status for r in await _rows(sessionmaker)}
    assert statuses == {"email": NotificationStatus.sent, "sms": NotificationStatus.pending}


async def test_blocked_user_is_not_notified(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    await _event(client, await auth_headers(alice.email))
    async with sessionmaker() as session:
        (await session.get(User, alice.id)).is_blocked = True
        await session.commit()
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    assert email.sent == []
    assert (await _rows(sessionmaker))[0].status == NotificationStatus.cancelled


async def test_channel_disabled_after_scheduling_is_cancelled(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    await _event(client, await auth_headers(alice.email))
    async with sessionmaker() as session:
        (await session.get(User, alice.id)).notify_email = False
        await session.commit()
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    assert email.sent == []
    assert (await _rows(sessionmaker))[0].status == NotificationStatus.cancelled


async def test_sms_without_phone_is_skipped(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, sms
):
    headers = await auth_headers(alice.email)
    await _enable_sms(client, headers)
    await _event(client, headers)
    async with sessionmaker() as session:
        (await session.get(User, alice.id)).phone = None
        await session.commit()
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    assert sms.sent == []
    sms_row = next(r for r in await _rows(sessionmaker) if r.channel.value == "sms")
    assert sms_row.status == NotificationStatus.skipped


async def test_finished_event_is_skipped(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    event = await _event(client, await auth_headers(alice.email))
    far_future = utcnow() + timedelta(days=3)
    await process_due(sessionmaker, senders, redis, settings, far_future)
    assert email.sent == []
    row = (await _rows(sessionmaker))[0]
    assert row.status == NotificationStatus.skipped
    assert event["id"] == str(row.event_id)


async def test_sms_daily_limit(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, sms
):
    settings = settings.model_copy(update={"sms_daily_limit": 1})
    headers = await auth_headers(alice.email)
    await _enable_sms(client, headers)
    await _event(client, headers, hours=1, title="First")
    await _event(client, headers, hours=1.2, title="Second")
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    assert len(sms.sent) == 1
    sms_rows = [r for r in await _rows(sessionmaker) if r.channel.value == "sms"]
    assert sorted(r.status.value for r in sms_rows) == ["sent", "skipped"]


async def test_batch_size_limits_one_cycle(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    settings = settings.model_copy(update={"worker_batch_size": 2})
    headers = await auth_headers(alice.email)
    for hours in (1, 1.1, 1.2):
        await _event(client, headers, hours=hours)
    now = await _due_time(sessionmaker)
    assert await process_due(sessionmaker, senders, redis, settings, now) == 2
    assert await process_due(sessionmaker, senders, redis, settings, now) == 1
    assert await process_due(sessionmaker, senders, redis, settings, now) == 0
    assert len(email.sent) == 3


async def test_notifications_are_sent_in_schedule_order(
    client, alice, auth_headers, sessionmaker, redis, settings, senders, email
):
    headers = await auth_headers(alice.email)
    await _event(client, headers, hours=1.2, title="Later")
    await _event(client, headers, hours=1, title="Sooner")
    await process_due(sessionmaker, senders, redis, settings, await _due_time(sessionmaker))
    assert ["Sooner" in m["subject"] for m in email.sent] == [True, False]

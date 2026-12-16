from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models import Notification, NotificationChannel, NotificationStatus
from app.models.base import utcnow

SETTINGS = "/users/me/notification-settings"


@pytest.fixture
def notifications(sessionmaker):
    async def fetch() -> list[Notification]:
        async with sessionmaker() as session:
            rows = await session.execute(select(Notification).order_by(Notification.channel))
            return list(rows.scalars())

    return fetch


def _event(hours: float = 24, length: float = 1, **extra) -> dict:
    start = utcnow() + timedelta(hours=hours)
    return {
        "title": "Meeting",
        "start": start.isoformat(),
        "end": (start + timedelta(hours=length)).isoformat(),
        **extra,
    }


async def _create(client, headers, **kwargs) -> dict:
    response = await client.post("/events", json=_event(**kwargs), headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


async def test_event_gets_email_notification_before_start(
    client: AsyncClient, alice, auth_headers, notifications
):
    event = await _create(client, await auth_headers(alice.email), hours=24)
    rows = await notifications()
    assert len(rows) == 1
    row = rows[0]
    assert row.channel == NotificationChannel.email
    assert row.status == NotificationStatus.pending
    assert row.user_id == alice.id
    assert row.scheduled_at == _parse(event["start"]) - timedelta(minutes=30)


async def test_sms_notification_is_added_when_enabled(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    await client.patch(
        SETTINGS,
        json={"phone": "+380671234567", "notifySms": True, "reminderMinutes": 10},
        headers=headers,
    )
    event = await _create(client, headers, hours=5)
    rows = await notifications()
    assert [r.channel for r in rows] == [NotificationChannel.email, NotificationChannel.sms]
    expected = _parse(event["start"]) - timedelta(minutes=10)
    assert all(r.scheduled_at == expected for r in rows)


async def test_no_notifications_when_all_channels_disabled(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    await client.patch(SETTINGS, json={"notifyEmail": False}, headers=headers)
    await _create(client, headers)
    assert await notifications() == []


async def test_event_starting_inside_lead_window_is_sent_immediately(
    client: AsyncClient, alice, auth_headers, notifications
):
    before = utcnow()
    await _create(client, await auth_headers(alice.email), hours=0.1)
    row = (await notifications())[0]
    assert before <= row.scheduled_at <= utcnow()


async def test_event_in_the_past_is_not_scheduled(
    client: AsyncClient, alice, auth_headers, notifications
):
    await _create(client, await auth_headers(alice.email), hours=-3)
    assert await notifications() == []


async def test_deleting_event_removes_notifications(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    event = await _create(client, headers)
    assert len(await notifications()) == 1
    assert (await client.delete(f"/events/{event['id']}", headers=headers)).status_code == 204
    assert await notifications() == []


async def test_deleting_user_removes_notifications(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    await _create(client, headers)
    assert (await client.delete("/users/me", headers=headers)).status_code == 204
    assert await notifications() == []


async def test_admin_created_event_notifies_the_owner_by_owner_settings(
    client: AsyncClient, alice, admin, auth_headers, notifications
):
    await client.patch(
        SETTINGS, json={"reminderMinutes": 120}, headers=await auth_headers(alice.email)
    )
    event = await _create(client, await auth_headers(admin.email), hours=24, ownerId=str(alice.id))
    row = (await notifications())[0]
    assert row.user_id == alice.id
    assert row.scheduled_at == _parse(event["start"]) - timedelta(minutes=120)


async def test_admin_cannot_create_event_for_missing_user(client: AsyncClient, admin, auth_headers):
    response = await client.post(
        "/events",
        json=_event(ownerId="00000000-0000-0000-0000-000000000000"),
        headers=await auth_headers(admin.email),
    )
    assert response.status_code == 404
    assert response.json()["code"] == "userNotFound"


async def test_changing_lead_time_reschedules_pending(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    event = await _create(client, headers, hours=24)
    await client.patch(SETTINGS, json={"reminderMinutes": 90}, headers=headers)
    row = (await notifications())[0]
    assert row.status == NotificationStatus.pending
    assert row.scheduled_at == _parse(event["start"]) - timedelta(minutes=90)


async def test_enabling_sms_backfills_future_events(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    await _create(client, headers, hours=24)
    await _create(client, headers, hours=48)
    await client.patch(
        SETTINGS, json={"phone": "+380671234567", "notifySms": True}, headers=headers
    )
    rows = await notifications()
    assert (
        sorted(r.channel for r in rows)
        == [NotificationChannel.email] * 2 + [NotificationChannel.sms] * 2
    )


async def test_disabling_channel_cancels_pending_and_reenabling_revives(
    client: AsyncClient, alice, auth_headers, notifications
):
    headers = await auth_headers(alice.email)
    await _create(client, headers)
    await client.patch(SETTINGS, json={"notifyEmail": False}, headers=headers)
    assert (await notifications())[0].status == NotificationStatus.cancelled
    await client.patch(SETTINGS, json={"notifyEmail": True}, headers=headers)
    rows = await notifications()
    assert len(rows) == 1
    assert rows[0].status == NotificationStatus.pending


async def test_already_sent_notification_is_not_resent_on_settings_change(
    client: AsyncClient, alice, auth_headers, notifications, sessionmaker
):
    headers = await auth_headers(alice.email)
    await _create(client, headers)
    async with sessionmaker() as session:
        row = (await session.execute(select(Notification))).scalar_one()
        row.status = NotificationStatus.sent
        row.sent_at = datetime.now(UTC)
        await session.commit()
    await client.patch(SETTINGS, json={"reminderMinutes": 5}, headers=headers)
    rows = await notifications()
    assert len(rows) == 1
    assert rows[0].status == NotificationStatus.sent


async def test_settings_change_ignores_past_events(
    client: AsyncClient, alice, auth_headers, notifications, sessionmaker
):
    headers = await auth_headers(alice.email)
    await _create(client, headers, hours=-5)
    await client.patch(SETTINGS, json={"reminderMinutes": 5}, headers=headers)
    assert await notifications() == []

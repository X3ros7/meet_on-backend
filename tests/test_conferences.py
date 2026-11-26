from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient

from app.models import Conference, ConferenceStatus


@pytest.fixture
def insert_conference(sessionmaker):
    async def factory(host, **fields) -> Conference:
        values = {
            "title": "Seeded",
            "description": "",
            "host_id": host.id,
            "start_at": datetime.now(UTC) + timedelta(days=1),
            "status": ConferenceStatus.scheduled,
            "reminder_enabled": False,
        }
        values.update(fields)
        async with sessionmaker() as session:
            conference = Conference(**values)
            session.add(conference)
            await session.commit()
            return conference

    return factory


def _in(delta: timedelta) -> str:
    return (datetime.now(UTC) + delta).isoformat()


async def test_requires_auth(client: AsyncClient):
    assert (await client.get("/conferences")).status_code == 401
    assert (await client.post("/conferences", json={"title": "x"})).status_code == 401


async def test_create_instant_conference_is_live(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/conferences",
        json={"title": "  Standup ", "description": "daily", "reminderEnabled": True},
        headers=await auth_headers(alice.email),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["title"] == "Standup"
    assert body["status"] == "live"
    assert body["hostId"] == str(alice.id)
    assert body["hostName"] == alice.name
    assert body["participantIds"] == []
    assert body["reminderEnabled"] is False
    assert body["endAt"] is None


async def test_create_with_past_start_is_live(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/conferences",
        json={"title": "Started", "startAt": _in(timedelta(minutes=-5))},
        headers=await auth_headers(alice.email),
    )
    assert response.json()["status"] == "live"


async def test_create_scheduled_conference(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/conferences",
        json={
            "title": "Planning",
            "startAt": _in(timedelta(days=1)),
            "endAt": _in(timedelta(days=1, hours=1)),
            "reminderEnabled": True,
        },
        headers=await auth_headers(alice.email),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "scheduled"
    assert body["reminderEnabled"] is True
    assert body["endAt"] is not None


async def test_create_ignores_client_supplied_host(client: AsyncClient, alice, bob, auth_headers):
    response = await client.post(
        "/conferences",
        json={"title": "Mine", "hostId": str(bob.id), "hostName": "Spoof"},
        headers=await auth_headers(alice.email),
    )
    assert response.json()["hostId"] == str(alice.id)
    assert response.json()["hostName"] == alice.name


async def test_create_end_before_start(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/conferences",
        json={
            "title": "Bad",
            "startAt": _in(timedelta(days=1)),
            "endAt": _in(timedelta(hours=2)),
        },
        headers=await auth_headers(alice.email),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "endBeforeStart"


async def test_create_instant_with_end_in_past_is_rejected(
    client: AsyncClient, alice, auth_headers
):
    response = await client.post(
        "/conferences",
        json={"title": "Bad", "endAt": _in(timedelta(minutes=-5))},
        headers=await auth_headers(alice.email),
    )
    assert response.status_code == 422
    assert response.json()["code"] == "endBeforeStart"


async def test_list_sorted_by_start_and_transitions_status(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    now = datetime.now(UTC)
    await insert_conference(alice, title="Future", start_at=now + timedelta(days=2))
    await insert_conference(
        bob, title="Due", start_at=now - timedelta(minutes=1), status=ConferenceStatus.scheduled
    )
    await insert_conference(
        bob,
        title="Over",
        start_at=now - timedelta(hours=2),
        end_at=now - timedelta(hours=1),
        status=ConferenceStatus.live,
    )
    response = await client.get("/conferences", headers=await auth_headers(alice.email))
    assert response.status_code == 200
    assert [(c["title"], c["status"]) for c in response.json()] == [
        ("Over", "ended"),
        ("Due", "live"),
        ("Future", "scheduled"),
    ]


async def test_join_live_conference_is_idempotent(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(
        alice, start_at=datetime.now(UTC) - timedelta(minutes=1), status=ConferenceStatus.live
    )
    headers = await auth_headers(bob.email)
    first = await client.post(f"/conferences/{conference.id}/join", headers=headers)
    second = await client.post(f"/conferences/{conference.id}/join", headers=headers)
    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["participantIds"] == [str(bob.id)]


async def test_join_scheduled_conference_fails(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    response = await client.post(
        f"/conferences/{conference.id}/join", headers=await auth_headers(bob.email)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conferenceNotStarted"


async def test_join_ended_conference_fails(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    now = datetime.now(UTC)
    conference = await insert_conference(
        alice,
        start_at=now - timedelta(hours=2),
        end_at=now - timedelta(hours=1),
        status=ConferenceStatus.live,
    )
    response = await client.post(
        f"/conferences/{conference.id}/join", headers=await auth_headers(bob.email)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conferenceEnded"


async def test_join_unknown_conference(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/conferences/00000000-0000-0000-0000-000000000000/join",
        headers=await auth_headers(alice.email),
    )
    assert response.status_code == 404
    assert response.json()["code"] == "conferenceNotFound"


async def test_scheduled_conference_becomes_joinable_when_due(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(alice, start_at=datetime.now(UTC) - timedelta(seconds=5))
    response = await client.post(
        f"/conferences/{conference.id}/join", headers=await auth_headers(bob.email)
    )
    assert response.status_code == 200
    assert response.json()["status"] == "live"


async def test_leave_removes_participant(client: AsyncClient, alice, bob, auth_headers):
    host_headers = await auth_headers(alice.email)
    bob_headers = await auth_headers(bob.email)
    conference = (
        await client.post("/conferences", json={"title": "Call"}, headers=host_headers)
    ).json()
    await client.post(f"/conferences/{conference['id']}/join", headers=bob_headers)
    response = await client.post(f"/conferences/{conference['id']}/leave", headers=bob_headers)
    assert response.status_code == 200
    assert response.json()["participantIds"] == []
    again = await client.post(f"/conferences/{conference['id']}/leave", headers=bob_headers)
    assert again.status_code == 200


async def test_set_reminder_by_host_and_admin_only(
    client: AsyncClient, alice, bob, admin, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    url = f"/conferences/{conference.id}"
    host = await client.patch(
        url, json={"reminderEnabled": True}, headers=await auth_headers(alice.email)
    )
    assert host.status_code == 200
    assert host.json()["reminderEnabled"] is True
    other = await client.patch(
        url, json={"reminderEnabled": False}, headers=await auth_headers(bob.email)
    )
    assert other.status_code == 403
    by_admin = await client.patch(
        url, json={"reminderEnabled": False}, headers=await auth_headers(admin.email)
    )
    assert by_admin.status_code == 200
    assert by_admin.json()["reminderEnabled"] is False


async def test_delete_conference_permissions(
    client: AsyncClient, alice, bob, admin, auth_headers, insert_conference
):
    first = await insert_conference(alice)
    second = await insert_conference(alice)
    forbidden = await client.delete(
        f"/conferences/{first.id}", headers=await auth_headers(bob.email)
    )
    assert forbidden.status_code == 403
    by_host = await client.delete(
        f"/conferences/{first.id}", headers=await auth_headers(alice.email)
    )
    assert by_host.status_code == 204
    by_admin = await client.delete(
        f"/conferences/{second.id}", headers=await auth_headers(admin.email)
    )
    assert by_admin.status_code == 204
    remaining = await client.get("/conferences", headers=await auth_headers(alice.email))
    assert remaining.json() == []
    missing = await client.delete(
        f"/conferences/{first.id}", headers=await auth_headers(alice.email)
    )
    assert missing.status_code == 404


async def test_host_name_follows_profile_rename(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    await client.post("/conferences", json={"title": "Call"}, headers=headers)
    await client.patch(
        "/users/me",
        json={"name": "Alice Renamed", "email": alice.email, "bio": ""},
        headers=headers,
    )
    response = await client.get("/conferences", headers=headers)
    assert response.json()[0]["hostName"] == "Alice Renamed"

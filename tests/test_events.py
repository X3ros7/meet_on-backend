from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


def _payload(title: str = "Study", hours_from_now: int = 24, length: int = 1, **extra) -> dict:
    start = datetime.now(UTC) + timedelta(hours=hours_from_now)
    return {
        "title": title,
        "start": start.isoformat(),
        "end": (start + timedelta(hours=length)).isoformat(),
        **extra,
    }


async def test_create_and_list_own_events_sorted(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    later = await client.post("/events", json=_payload("Later", 48), headers=headers)
    sooner = await client.post(
        "/events",
        json=_payload("Sooner", 2, ownerId=str(alice.id), description=" notes "),
        headers=headers,
    )
    assert later.status_code == 201
    assert sooner.status_code == 201
    assert sooner.json()["description"] == "notes"
    assert sooner.json()["ownerId"] == str(alice.id)

    response = await client.get("/events", params={"userId": str(alice.id)}, headers=headers)
    assert [e["title"] for e in response.json()] == ["Sooner", "Later"]
    assert set(response.json()[0]) == {"id", "ownerId", "title", "description", "start", "end"}


async def test_list_defaults_to_current_user(client: AsyncClient, alice, bob, auth_headers):
    await client.post("/events", json=_payload("Alice"), headers=await auth_headers(alice.email))
    await client.post("/events", json=_payload("Bob"), headers=await auth_headers(bob.email))
    response = await client.get("/events", headers=await auth_headers(bob.email))
    assert [e["title"] for e in response.json()] == ["Bob"]


async def test_naive_datetimes_are_treated_as_utc(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.post(
        "/events",
        json={"title": "Naive", "start": "2030-05-01T09:00:00", "end": "2030-05-01T10:00:00"},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["start"] == "2030-05-01T09:00:00Z"


async def test_offset_datetimes_are_normalized_to_utc(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/events",
        json={
            "title": "Offset",
            "start": "2030-05-01T09:00:00+03:00",
            "end": "2030-05-01T10:00:00+03:00",
        },
        headers=await auth_headers(alice.email),
    )
    assert response.json()["start"] == "2030-05-01T06:00:00Z"


async def test_cannot_read_or_create_for_other_users(client: AsyncClient, alice, bob, auth_headers):
    headers = await auth_headers(alice.email)
    read = await client.get("/events", params={"userId": str(bob.id)}, headers=headers)
    create = await client.post("/events", json=_payload(ownerId=str(bob.id)), headers=headers)
    assert read.status_code == 403
    assert create.status_code == 403
    assert read.json()["code"] == "forbidden"


async def test_admin_can_manage_other_users_events(client: AsyncClient, alice, admin, auth_headers):
    headers = await auth_headers(admin.email)
    created = await client.post("/events", json=_payload(ownerId=str(alice.id)), headers=headers)
    assert created.status_code == 201
    listed = await client.get("/events", params={"userId": str(alice.id)}, headers=headers)
    assert len(listed.json()) == 1
    deleted = await client.delete(f"/events/{created.json()['id']}", headers=headers)
    assert deleted.status_code == 204


async def test_end_must_be_after_start(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    start = datetime.now(UTC) + timedelta(hours=1)
    for end in (start, start - timedelta(minutes=5)):
        response = await client.post(
            "/events",
            json={"title": "Bad", "start": start.isoformat(), "end": end.isoformat()},
            headers=headers,
        )
        assert response.status_code == 422
        assert response.json()["code"] == "endBeforeStart"


async def test_title_is_required(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        "/events", json=_payload(title="   "), headers=await auth_headers(alice.email)
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation"


async def test_delete_event_permissions(client: AsyncClient, alice, bob, auth_headers):
    alice_headers = await auth_headers(alice.email)
    created = (await client.post("/events", json=_payload(), headers=alice_headers)).json()
    forbidden = await client.delete(
        f"/events/{created['id']}", headers=await auth_headers(bob.email)
    )
    assert forbidden.status_code == 403
    ok = await client.delete(f"/events/{created['id']}", headers=alice_headers)
    assert ok.status_code == 204
    missing = await client.delete(f"/events/{created['id']}", headers=alice_headers)
    assert missing.status_code == 404
    assert missing.json()["code"] == "eventNotFound"


async def test_events_require_auth(client: AsyncClient):
    assert (await client.get("/events")).status_code == 401

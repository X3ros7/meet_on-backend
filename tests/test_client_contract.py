import json
from datetime import UTC, datetime, timedelta

from httpx import AsyncClient


def _dart_utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def _dart_local(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}"


JSON = {"Content-Type": "application/json", "Accept": "application/json"}


async def test_post_without_data_sends_json_null_body(client: AsyncClient, alice, bob):
    login = await client.post(
        "/auth/login",
        content='{"email":"alice@example.com","password":"Passw0rdOK"}',
        headers=JSON,
    )
    headers = {**JSON, "Authorization": f"Bearer {login.json()['token']}"}
    conference = await client.post(
        "/conferences",
        content='{"title":"Call","description":"","startAt":null,"endAt":null,"reminderEnabled":false}',
        headers=headers,
    )
    assert conference.status_code == 201
    conference_id = conference.json()["id"]

    joined = await client.post(
        f"/conferences/{conference_id}/join", content="null", headers=headers
    )
    assert joined.status_code == 200
    assert joined.json()["participantIds"] == [str(alice.id)]

    left = await client.post(f"/conferences/{conference_id}/leave", content="null", headers=headers)
    assert left.status_code == 200
    assert left.json()["participantIds"] == []

    logout = await client.post("/auth/logout", content="null", headers=headers)
    assert logout.status_code == 204
    assert logout.content == b""


async def test_dart_datetime_formats_are_accepted(client: AsyncClient, alice, auth_headers):
    headers = {**JSON, **await auth_headers(alice.email)}
    start = datetime.now(UTC).replace(microsecond=123000) + timedelta(days=1)
    end = start + timedelta(hours=1)

    utc_event = await client.post(
        "/events",
        content=json.dumps(
            {
                "ownerId": str(alice.id),
                "title": "UTC",
                "description": "",
                "start": _dart_utc(start),
                "end": _dart_utc(end),
            }
        ),
        headers=headers,
    )
    assert utc_event.status_code == 201
    assert utc_event.json()["start"].startswith(start.strftime("%Y-%m-%dT%H:%M:%S"))

    local_event = await client.post(
        "/events",
        content=json.dumps(
            {
                "ownerId": str(alice.id),
                "title": "Local",
                "description": "",
                "start": _dart_local(start),
                "end": _dart_local(end),
            }
        ),
        headers=headers,
    )
    assert local_event.status_code == 201

    conference = await client.post(
        "/conferences",
        content=json.dumps(
            {
                "title": "Sched",
                "description": "",
                "startAt": _dart_utc(start),
                "endAt": _dart_utc(end),
                "reminderEnabled": True,
            }
        ),
        headers=headers,
    )
    assert conference.status_code == 201
    assert conference.json()["status"] == "scheduled"


async def test_responses_contain_every_field_the_dart_models_read(
    client: AsyncClient, alice, auth_headers
):
    headers = await auth_headers(alice.email)
    start = datetime.now(UTC) + timedelta(days=1)
    event = await client.post(
        "/events",
        json={
            "title": "E",
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
        },
        headers=headers,
    )
    conference = await client.post("/conferences", json={"title": "C"}, headers=headers)
    me = await client.get("/users/me", headers=headers)

    assert {"id", "name", "email", "role", "isBlocked", "bio", "createdAt"} <= set(me.json())
    assert {
        "id",
        "title",
        "description",
        "hostId",
        "hostName",
        "startAt",
        "endAt",
        "status",
        "participantIds",
        "reminderEnabled",
    } <= set(conference.json())
    assert {"id", "ownerId", "title", "description", "start", "end"} <= set(event.json())
    assert me.json()["role"] in {"user", "admin"}
    assert conference.json()["status"] in {"scheduled", "live", "ended"}


async def test_auth_response_shape_matches_api_auth_repository(client: AsyncClient, alice):
    response = await client.post(
        "/auth/login", json={"email": alice.email, "password": "Passw0rdOK"}
    )
    body = response.json()
    assert isinstance(body["token"], str)
    assert {"id", "name", "email", "role", "isBlocked", "bio", "createdAt"} <= set(body["user"])


async def test_error_body_has_message_field_read_by_api_client(client: AsyncClient):
    response = await client.post("/auth/login", json={"email": "x@example.com", "password": "nope"})
    body = response.json()
    assert isinstance(body["message"], str) and body["message"]
    assert response.status_code == 401


async def test_regular_user_cannot_list_users_for_room_participant_names(
    client: AsyncClient, alice, auth_headers
):
    response = await client.get("/admin/users", headers=await auth_headers(alice.email))
    assert response.status_code == 403

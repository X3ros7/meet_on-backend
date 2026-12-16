import base64
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.livekit.client import LiveKitClient, LiveKitError
from app.livekit.tokens import conference_id_from_room, room_name
from app.models import Conference, ConferenceStatus

API_KEY = "devkey"
API_SECRET = "devsecret-devsecret-devsecret-0123456789"
LIVEKIT_URL = "wss://meeton.livekit.cloud"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite://",
        redis_url="redis://localhost:6379/0",
        secret_key="test-secret-key-test-secret-key-0123456789",
        login_max_attempts=3,
        login_window_seconds=60,
        livekit_url=LIVEKIT_URL,
        livekit_api_key=API_KEY,
        livekit_api_secret=API_SECRET,
    )


@pytest.fixture
def insert_conference(sessionmaker):
    async def factory(host, **fields) -> Conference:
        values = {
            "title": "Seeded",
            "description": "",
            "host_id": host.id,
            "start_at": datetime.now(UTC) - timedelta(minutes=5),
            "status": ConferenceStatus.live,
            "reminder_enabled": False,
        }
        values.update(fields)
        async with sessionmaker() as session:
            conference = Conference(**values)
            session.add(conference)
            await session.commit()
            return conference

    return factory


@pytest.fixture
def closed_rooms(monkeypatch) -> list[str]:
    rooms: list[str] = []

    async def delete_room(self, room: str) -> None:
        rooms.append(room)

    monkeypatch.setattr(LiveKitClient, "delete_room", delete_room)
    return rooms


def decode(token: str) -> dict:
    return jwt.decode(token, API_SECRET, algorithms=["HS256"], options={"verify_aud": False})


def signed_webhook(payload: dict, *, secret: str = API_SECRET, body: bytes | None = None):
    raw = body if body is not None else json.dumps(payload).encode()
    digest = base64.b64encode(hashlib.sha256(raw).digest()).decode()
    now = int(datetime.now(UTC).timestamp())
    token = jwt.encode(
        {"iss": API_KEY, "nbf": now, "exp": now + 300, "sha256": digest},
        secret,
        algorithm="HS256",
    )
    return raw, {"Authorization": token, "Content-Type": "application/webhook+json"}


def test_settings_require_all_livekit_values():
    base = {
        "database_url": "sqlite+aiosqlite://",
        "redis_url": "redis://localhost:6379/0",
        "secret_key": "test-secret-key-test-secret-key-0123456789",
    }
    with pytest.raises(ValidationError):
        Settings(**base, livekit_url=LIVEKIT_URL)
    with pytest.raises(ValidationError):
        Settings(**base, livekit_api_key=API_KEY, livekit_api_secret=API_SECRET)
    with pytest.raises(ValidationError):
        Settings(
            **base,
            livekit_url="https://meeton.livekit.cloud",
            livekit_api_key=API_KEY,
            livekit_api_secret=API_SECRET,
        )
    assert Settings(**base).livekit_enabled is False


def test_server_url_is_derived_from_ws_url(settings: Settings):
    assert settings.livekit_server_url == "https://meeton.livekit.cloud"
    local = settings.model_copy(
        update={"livekit_url": "ws://localhost:7880", "livekit_api_url": "http://livekit:7880/"}
    )
    assert local.livekit_server_url == "http://livekit:7880"
    plain = settings.model_copy(update={"livekit_url": "ws://localhost:7880"})
    assert plain.livekit_server_url == "http://localhost:7880"


def test_room_name_round_trip():
    conference_id = uuid.uuid4()
    assert conference_id_from_room(room_name(conference_id)) == conference_id
    assert conference_id_from_room("other-room") is None
    assert conference_id_from_room("conference-not-a-uuid") is None


async def test_token_requires_auth(client: AsyncClient):
    response = await client.post(f"/conferences/{uuid.uuid4()}/token")
    assert response.status_code == 401


async def test_token_for_live_conference(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    response = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(bob.email)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["url"] == LIVEKIT_URL
    assert body["roomName"] == room_name(conference.id)
    assert body["identity"] == str(bob.id)
    claims = decode(body["token"])
    assert claims["iss"] == API_KEY
    assert claims["sub"] == str(bob.id)
    assert claims["name"] == bob.name
    assert claims["video"]["room"] == room_name(conference.id)
    assert claims["video"]["roomJoin"] is True
    assert claims["video"]["canPublish"] is True
    assert claims["video"]["roomAdmin"] is False
    assert claims["exp"] - claims["iat"] == 7200
    expires_at = datetime.fromisoformat(body["expiresAt"])
    assert abs(expires_at.timestamp() - claims["exp"]) < 2


async def test_host_and_admin_get_room_admin(
    client: AsyncClient, alice, admin, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    for user in (alice, admin):
        response = await client.post(
            f"/conferences/{conference.id}/token", headers=await auth_headers(user.email)
        )
        assert decode(response.json()["token"])["video"]["roomAdmin"] is True


async def test_token_lifetime_is_capped_by_conference_end(
    client: AsyncClient, alice, auth_headers, insert_conference
):
    conference = await insert_conference(alice, end_at=datetime.now(UTC) + timedelta(minutes=10))
    response = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(alice.email)
    )
    claims = decode(response.json()["token"])
    assert 500 <= claims["exp"] - claims["iat"] <= 600


async def test_token_rejected_before_start(
    client: AsyncClient, alice, auth_headers, insert_conference
):
    conference = await insert_conference(
        alice,
        status=ConferenceStatus.scheduled,
        start_at=datetime.now(UTC) + timedelta(days=1),
    )
    response = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conferenceNotStarted"


async def test_token_rejected_after_end(
    client: AsyncClient, alice, auth_headers, insert_conference
):
    conference = await insert_conference(
        alice,
        status=ConferenceStatus.ended,
        start_at=datetime.now(UTC) - timedelta(hours=2),
        end_at=datetime.now(UTC) - timedelta(hours=1),
    )
    response = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 409
    assert response.json()["code"] == "conferenceEnded"


async def test_token_for_unknown_conference(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        f"/conferences/{uuid.uuid4()}/token", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 404
    assert response.json()["code"] == "conferenceNotFound"


async def test_token_when_livekit_not_configured(
    client: AsyncClient, settings: Settings, alice, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    client._transport.app.dependency_overrides[get_settings] = lambda: settings.model_copy(
        update={"livekit_url": None}
    )
    response = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 503
    assert response.json()["code"] == "livekitNotConfigured"


async def test_host_can_end_conference(
    client: AsyncClient, alice, auth_headers, insert_conference, closed_rooms
):
    conference = await insert_conference(alice)
    response = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ended"
    assert body["endAt"] is not None
    assert closed_rooms == [room_name(conference.id)]

    again = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(alice.email)
    )
    assert again.status_code == 200
    assert again.json()["status"] == "ended"
    assert again.json()["endAt"] == body["endAt"]

    token = await client.post(
        f"/conferences/{conference.id}/token", headers=await auth_headers(alice.email)
    )
    assert token.status_code == 409


async def test_admin_can_end_and_stranger_cannot(
    client: AsyncClient, alice, bob, admin, auth_headers, insert_conference, closed_rooms
):
    conference = await insert_conference(alice)
    denied = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(bob.email)
    )
    assert denied.status_code == 403
    assert closed_rooms == []
    allowed = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(admin.email)
    )
    assert allowed.status_code == 200
    assert allowed.json()["status"] == "ended"


async def test_end_scheduled_conference(
    client: AsyncClient, alice, auth_headers, insert_conference, closed_rooms
):
    conference = await insert_conference(
        alice,
        status=ConferenceStatus.scheduled,
        start_at=datetime.now(UTC) + timedelta(days=1),
    )
    response = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ended"
    assert datetime.fromisoformat(body["endAt"]) >= datetime.fromisoformat(body["startAt"])


async def test_end_unknown_conference(client: AsyncClient, alice, auth_headers):
    response = await client.post(
        f"/conferences/{uuid.uuid4()}/end", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 404


async def test_delete_closes_room(
    client: AsyncClient, alice, auth_headers, insert_conference, closed_rooms
):
    conference = await insert_conference(alice)
    response = await client.delete(
        f"/conferences/{conference.id}", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 204
    assert closed_rooms == [room_name(conference.id)]


async def test_livekit_outage_does_not_break_end(
    client: AsyncClient, alice, auth_headers, insert_conference, monkeypatch
):
    async def broken(self, room: str) -> None:
        raise LiveKitError("down")

    monkeypatch.setattr(LiveKitClient, "delete_room", broken)
    conference = await insert_conference(alice)
    response = await client.post(
        f"/conferences/{conference.id}/end", headers=await auth_headers(alice.email)
    )
    assert response.status_code == 200
    assert response.json()["status"] == "ended"


async def test_client_delete_room_request(settings: Settings):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    livekit = LiveKitClient(settings, transport=httpx.MockTransport(handler))
    await livekit.delete_room("conference-1")

    request = seen[0]
    assert str(request.url) == "https://meeton.livekit.cloud/twirp/livekit.RoomService/DeleteRoom"
    assert json.loads(request.content) == {"room": "conference-1"}
    claims = decode(request.headers["Authorization"].removeprefix("Bearer "))
    assert claims["iss"] == API_KEY
    assert claims["video"]["roomCreate"] is True
    assert claims["video"]["roomAdmin"] is True
    assert claims["video"]["room"] == "conference-1"


async def test_client_remove_participant_request(settings: Settings):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    livekit = LiveKitClient(settings, transport=httpx.MockTransport(handler))
    await livekit.remove_participant("conference-1", "user-1")

    assert seen[0].url.path.endswith("/RemoveParticipant")
    assert json.loads(seen[0].content) == {"room": "conference-1", "identity": "user-1"}


async def test_client_treats_missing_room_as_success(settings: Settings):
    transport = httpx.MockTransport(lambda request: httpx.Response(404, json={"code": "not_found"}))
    await LiveKitClient(settings, transport=transport).delete_room("conference-1")


async def test_client_raises_on_server_error(settings: Settings):
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    with pytest.raises(LiveKitError):
        await LiveKitClient(settings, transport=transport).delete_room("conference-1")


async def test_client_raises_on_network_error(settings: Settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(LiveKitError):
        await LiveKitClient(settings, transport=httpx.MockTransport(handler)).delete_room("r")


async def test_client_does_nothing_when_disabled(settings: Settings):
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not be called")

    disabled = settings.model_copy(update={"livekit_url": None})
    await LiveKitClient(disabled, transport=httpx.MockTransport(handler)).delete_room("r")


async def _participants(client: AsyncClient, headers: dict[str, str], conference_id) -> list[str]:
    response = await client.get("/conferences", headers=headers)
    item = next(c for c in response.json() if c["id"] == str(conference_id))
    return item["participantIds"]


async def test_webhook_tracks_participants(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    headers = await auth_headers(alice.email)
    joined = {
        "event": "participant_joined",
        "room": {"name": room_name(conference.id)},
        "participant": {"identity": str(bob.id)},
    }
    body, webhook_headers = signed_webhook(joined)
    assert (
        await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    ).status_code == 204
    assert await _participants(client, headers, conference.id) == [str(bob.id)]

    body, webhook_headers = signed_webhook(joined)
    assert (
        await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    ).status_code == 204
    assert await _participants(client, headers, conference.id) == [str(bob.id)]

    left = {**joined, "event": "participant_left"}
    body, webhook_headers = signed_webhook(left)
    assert (
        await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    ).status_code == 204
    assert await _participants(client, headers, conference.id) == []


async def test_webhook_room_finished_clears_participants(
    client: AsyncClient, alice, bob, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    headers = await auth_headers(alice.email)
    room = {"name": room_name(conference.id)}
    for user in (alice, bob):
        body, webhook_headers = signed_webhook(
            {"event": "participant_joined", "room": room, "participant": {"identity": str(user.id)}}
        )
        await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    assert len(await _participants(client, headers, conference.id)) == 2

    body, webhook_headers = signed_webhook({"event": "room_finished", "room": room})
    assert (
        await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    ).status_code == 204
    assert await _participants(client, headers, conference.id) == []


async def test_webhook_ignores_unknown_rooms_users_and_events(
    client: AsyncClient, alice, auth_headers, insert_conference
):
    conference = await insert_conference(alice)
    headers = await auth_headers(alice.email)
    payloads = [
        {
            "event": "participant_joined",
            "room": {"name": "other"},
            "participant": {"identity": str(alice.id)},
        },
        {
            "event": "participant_joined",
            "room": {"name": room_name(uuid.uuid4())},
            "participant": {"identity": str(alice.id)},
        },
        {
            "event": "participant_joined",
            "room": {"name": room_name(conference.id)},
            "participant": {"identity": str(uuid.uuid4())},
        },
        {
            "event": "participant_joined",
            "room": {"name": room_name(conference.id)},
            "participant": {"identity": "guest"},
        },
        {
            "event": "track_published",
            "room": {"name": room_name(conference.id)},
            "participant": {"identity": str(alice.id)},
        },
        {"event": "room_started"},
    ]
    for payload in payloads:
        body, webhook_headers = signed_webhook(payload)
        response = await client.post("/livekit/webhook", content=body, headers=webhook_headers)
        assert response.status_code == 204
    assert await _participants(client, headers, conference.id) == []


async def test_webhook_rejects_bad_signatures(client: AsyncClient, alice, insert_conference):
    conference = await insert_conference(alice)
    payload = {
        "event": "participant_joined",
        "room": {"name": room_name(conference.id)},
        "participant": {"identity": str(alice.id)},
    }

    body, _ = signed_webhook(payload)
    missing = await client.post("/livekit/webhook", content=body)
    assert missing.status_code == 401
    assert missing.json()["code"] == "invalidWebhook"

    body, webhook_headers = signed_webhook(payload, secret="x" * 40)
    wrong_secret = await client.post("/livekit/webhook", content=body, headers=webhook_headers)
    assert wrong_secret.status_code == 401

    _, webhook_headers = signed_webhook(payload)
    tampered = await client.post(
        "/livekit/webhook",
        content=json.dumps({**payload, "event": "room_finished"}).encode(),
        headers=webhook_headers,
    )
    assert tampered.status_code == 401

    body, webhook_headers = signed_webhook(payload, body=b"not json")
    not_json = await client.post("/livekit/webhook", content=b"not json", headers=webhook_headers)
    assert not_json.status_code == 401

    garbage = await client.post(
        "/livekit/webhook", content=body, headers={"Authorization": "garbage"}
    )
    assert garbage.status_code == 401


async def test_webhook_when_livekit_not_configured(client: AsyncClient, settings: Settings):
    client._transport.app.dependency_overrides[get_settings] = lambda: settings.model_copy(
        update={"livekit_api_secret": None}
    )
    response = await client.post("/livekit/webhook", content=b"{}")
    assert response.status_code == 503

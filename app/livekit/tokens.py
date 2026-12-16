import uuid
from datetime import UTC, datetime

import jwt

from app.config import Settings

ROOM_PREFIX = "conference-"


def room_name(conference_id: uuid.UUID) -> str:
    return f"{ROOM_PREFIX}{conference_id}"


def conference_id_from_room(name: str) -> uuid.UUID | None:
    if not name.startswith(ROOM_PREFIX):
        return None
    try:
        return uuid.UUID(name[len(ROOM_PREFIX) :])
    except ValueError:
        return None


def _secret(settings: Settings) -> str:
    return settings.livekit_api_secret.get_secret_value() if settings.livekit_api_secret else ""


def create_access_token(
    settings: Settings,
    *,
    identity: str,
    name: str,
    room: str,
    room_admin: bool,
    ttl_seconds: int,
    now: datetime | None = None,
) -> str:
    issued = int((now or datetime.now(UTC)).timestamp())
    payload = {
        "iss": settings.livekit_api_key,
        "sub": identity,
        "jti": identity,
        "name": name,
        "iat": issued,
        "nbf": issued,
        "exp": issued + ttl_seconds,
        "video": {
            "room": room,
            "roomJoin": True,
            "canPublish": True,
            "canSubscribe": True,
            "canPublishData": True,
            "roomAdmin": room_admin,
        },
    }
    return jwt.encode(payload, _secret(settings), algorithm="HS256")


def create_server_token(
    settings: Settings, *, room: str | None = None, ttl_seconds: int = 60
) -> str:
    issued = int(datetime.now(UTC).timestamp())
    grants: dict[str, object] = {"roomCreate": True, "roomAdmin": True, "roomList": True}
    if room is not None:
        grants["room"] = room
    payload = {
        "iss": settings.livekit_api_key,
        "nbf": issued,
        "exp": issued + ttl_seconds,
        "video": grants,
    }
    return jwt.encode(payload, _secret(settings), algorithm="HS256")

import httpx

from app.config import Settings
from app.livekit.tokens import create_server_token


class LiveKitError(Exception):
    pass


class LiveKitClient:
    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._settings = settings
        self._transport = transport

    @property
    def enabled(self) -> bool:
        return self._settings.livekit_enabled

    async def _call(self, method: str, payload: dict[str, str], *, room: str) -> None:
        url = f"{self._settings.livekit_server_url}/twirp/livekit.RoomService/{method}"
        token = create_server_token(self._settings, room=room)
        try:
            async with httpx.AsyncClient(timeout=10, transport=self._transport) as client:
                response = await client.post(
                    url, json=payload, headers={"Authorization": f"Bearer {token}"}
                )
        except httpx.HTTPError as exc:
            raise LiveKitError(f"LiveKit request failed: {exc}") from exc
        if response.status_code == 404:
            return
        if response.status_code >= 400:
            raise LiveKitError(f"LiveKit responded {response.status_code}: {response.text[:300]}")

    async def delete_room(self, room: str) -> None:
        if not self.enabled:
            return
        await self._call("DeleteRoom", {"room": room}, room=room)

    async def remove_participant(self, room: str, identity: str) -> None:
        if not self.enabled:
            return
        await self._call("RemoveParticipant", {"room": room, "identity": identity}, room=room)

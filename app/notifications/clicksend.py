import httpx

from app.config import Settings
from app.notifications.base import DeliveryError


class ClickSendSmsSender:
    url = "https://rest.clicksend.com/v3/sms/send"

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._username = settings.clicksend_username or ""
        self._api_key = (
            settings.clicksend_api_key.get_secret_value() if settings.clicksend_api_key else ""
        )
        self._from = settings.clicksend_from
        self._transport = transport

    def build_payload(self, *, to: str, body: str) -> dict:
        message: dict[str, str] = {"source": "meeton", "body": body, "to": to}
        if self._from:
            message["from"] = self._from
        return {"messages": [message]}

    async def send(self, *, to: str, body: str) -> None:
        try:
            async with httpx.AsyncClient(
                auth=(self._username, self._api_key), timeout=15, transport=self._transport
            ) as client:
                response = await client.post(self.url, json=self.build_payload(to=to, body=body))
        except httpx.HTTPError as exc:
            raise DeliveryError(f"ClickSend request failed: {exc}") from exc
        if response.status_code >= 400:
            raise DeliveryError(
                f"ClickSend responded {response.status_code}: {response.text[:300]}"
            )
        try:
            messages = response.json()["data"]["messages"]
        except (ValueError, KeyError, TypeError) as exc:
            raise DeliveryError(
                f"ClickSend returned an unexpected response: {response.text[:300]}"
            ) from exc
        for message in messages:
            if message.get("status") != "SUCCESS":
                raise DeliveryError(f"ClickSend rejected the message: {message.get('status')}")

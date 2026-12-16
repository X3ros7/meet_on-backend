import httpx

from app.config import Settings
from app.notifications.base import DeliveryError


class TwilioSmsSender:
    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._sid = settings.twilio_account_sid or ""
        self._token = (
            settings.twilio_auth_token.get_secret_value() if settings.twilio_auth_token else ""
        )
        self._from = settings.twilio_from_number
        self._service = settings.twilio_messaging_service_sid
        self._transport = transport

    @property
    def url(self) -> str:
        return f"https://api.twilio.com/2010-04-01/Accounts/{self._sid}/Messages.json"

    def build_payload(self, *, to: str, body: str) -> dict[str, str]:
        payload = {"To": to, "Body": body}
        if self._service:
            payload["MessagingServiceSid"] = self._service
        elif self._from:
            payload["From"] = self._from
        return payload

    async def send(self, *, to: str, body: str) -> None:
        try:
            async with httpx.AsyncClient(
                auth=(self._sid, self._token), timeout=15, transport=self._transport
            ) as client:
                response = await client.post(self.url, data=self.build_payload(to=to, body=body))
        except httpx.HTTPError as exc:
            raise DeliveryError(f"Twilio request failed: {exc}") from exc
        if response.status_code >= 400:
            raise DeliveryError(f"Twilio responded {response.status_code}: {response.text[:300]}")

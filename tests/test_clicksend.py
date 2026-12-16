import base64
import json

import httpx
import pytest

from app.config import Settings
from app.notifications.base import DeliveryError
from app.notifications.clicksend import ClickSendSmsSender
from app.notifications.factory import build_senders

BASE = {
    "database_url": "sqlite+aiosqlite://",
    "redis_url": "redis://localhost:6379/0",
    "secret_key": "test-secret-key-test-secret-key-0123456789",
}
CLICKSEND = {
    "sms_backend": "clicksend",
    "clicksend_username": "me@example.com",
    "clicksend_api_key": "key-123",
}


def _settings(**extra) -> Settings:
    return Settings(_env_file=None, **BASE, **extra)


def _sender(handler, **extra) -> ClickSendSmsSender:
    settings = _settings(**CLICKSEND, **extra)
    return ClickSendSmsSender(settings, transport=httpx.MockTransport(handler))


def _ok(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"data": {"messages": [{"status": "SUCCESS"}]}})


def test_clicksend_backend_is_selected():
    assert isinstance(build_senders(_settings(**CLICKSEND)).sms, ClickSendSmsSender)


@pytest.mark.parametrize("missing", ["clicksend_username", "clicksend_api_key"])
def test_clicksend_backend_requires_credentials(missing):
    values = {k: v for k, v in CLICKSEND.items() if k != missing}
    with pytest.raises(ValueError, match="CLICKSEND_USERNAME"):
        _settings(**values)


async def test_sends_json_request_with_basic_auth():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok(request)

    await _sender(handler).send(to="+380990986395", body="Нагадування: Захист")

    request = seen[0]
    assert str(request.url) == "https://rest.clicksend.com/v3/sms/send"
    expected = base64.b64encode(b"me@example.com:key-123").decode()
    assert request.headers["Authorization"] == f"Basic {expected}"
    message = json.loads(request.content)["messages"][0]
    assert message["to"] == "+380990986395"
    assert message["body"] == "Нагадування: Захист"
    assert "from" not in message


async def test_sender_name_is_sent_when_configured():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok(request)

    await _sender(handler, clicksend_from="MeetOn").send(to="+380990986395", body="x")
    assert json.loads(seen[0].content)["messages"][0]["from"] == "MeetOn"


async def test_rejected_message_raises_with_status():
    def handler(request: httpx.Request) -> httpx.Response:
        body = {"data": {"messages": [{"status": "COUNTRY_NOT_ENABLED"}]}}
        return httpx.Response(200, json=body)

    with pytest.raises(DeliveryError, match="COUNTRY_NOT_ENABLED"):
        await _sender(handler).send(to="+380990986395", body="x")


async def test_http_error_raises():
    with pytest.raises(DeliveryError, match="401"):
        await _sender(lambda request: httpx.Response(401, text="denied")).send(
            to="+380990986395", body="x"
        )


async def test_unexpected_body_raises():
    with pytest.raises(DeliveryError, match="unexpected"):
        await _sender(lambda request: httpx.Response(200, text="<html>")).send(
            to="+380990986395", body="x"
        )


async def test_network_error_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(DeliveryError, match="request failed"):
        await _sender(handler).send(to="+380990986395", body="x")

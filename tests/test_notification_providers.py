import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.config import Settings
from app.notifications.base import DeliveryError
from app.notifications.console import ConsoleEmailSender, ConsoleSmsSender
from app.notifications.factory import build_senders
from app.notifications.smtp import SmtpEmailSender
from app.notifications.twilio import TwilioSmsSender

BASE = {
    "database_url": "sqlite+aiosqlite://",
    "redis_url": "redis://localhost:6379/0",
    "secret_key": "test-secret-key-test-secret-key-0123456789",
}


def _settings(**extra) -> Settings:
    return Settings(_env_file=None, **BASE, **extra)


SMTP = {
    "email_backend": "smtp",
    "smtp_host": "smtp.example.com",
    "smtp_from": "MeetOn <no-reply@example.com>",
    "smtp_username": "mailer",
    "smtp_password": "s3cret",
}
TWILIO = {
    "sms_backend": "twilio",
    "twilio_account_sid": "AC123",
    "twilio_auth_token": "tok",
    "twilio_from_number": "+15005550006",
}


def test_default_backends_are_console():
    senders = build_senders(_settings())
    assert isinstance(senders.email, ConsoleEmailSender)
    assert isinstance(senders.sms, ConsoleSmsSender)


def test_configured_backends_are_selected():
    senders = build_senders(_settings(**SMTP, **TWILIO))
    assert isinstance(senders.email, SmtpEmailSender)
    assert isinstance(senders.sms, TwilioSmsSender)


def test_smtp_backend_requires_host_and_sender():
    with pytest.raises(ValueError, match="SMTP_HOST"):
        _settings(email_backend="smtp")


@pytest.mark.parametrize(
    "missing", ["twilio_account_sid", "twilio_auth_token", "twilio_from_number"]
)
def test_twilio_backend_requires_credentials(missing):
    values = {**TWILIO}
    values.pop(missing)
    with pytest.raises(ValueError, match="TWILIO"):
        _settings(**values)


def test_twilio_accepts_messaging_service_instead_of_number():
    values = {**TWILIO, "twilio_messaging_service_sid": "MG1"}
    values.pop("twilio_from_number")
    assert _settings(**values).twilio_messaging_service_sid == "MG1"


def test_secrets_are_not_printed():
    text = repr(_settings(**SMTP, **TWILIO))
    assert "s3cret" not in text
    assert "tok'" not in text


def test_smtp_message_headers():
    sender = SmtpEmailSender(_settings(**SMTP))
    message = sender.build_message(to="user@example.com", subject="Hello", body="Body text")
    assert message["To"] == "user@example.com"
    assert message["From"] == "MeetOn <no-reply@example.com>"
    assert message["Subject"] == "Hello"
    assert message.get_content().strip() == "Body text"


async def test_smtp_send_passes_connection_settings(monkeypatch):
    captured = {}

    async def fake_send(message, **kwargs):
        captured["message"] = message
        captured.update(kwargs)

    monkeypatch.setattr("app.notifications.smtp.aiosmtplib.send", fake_send)
    await SmtpEmailSender(_settings(**SMTP)).send(to="u@example.com", subject="S", body="B")
    assert captured["hostname"] == "smtp.example.com"
    assert captured["port"] == 587
    assert captured["username"] == "mailer"
    assert captured["password"] == "s3cret"
    assert captured["start_tls"] is True
    assert captured["use_tls"] is False
    assert captured["message"]["To"] == "u@example.com"


async def test_smtp_implicit_tls_disables_starttls(monkeypatch):
    captured = {}

    async def fake_send(message, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("app.notifications.smtp.aiosmtplib.send", fake_send)
    settings = _settings(**SMTP, smtp_use_tls=True, smtp_port=465)
    await SmtpEmailSender(settings).send(to="u@example.com", subject="S", body="B")
    assert captured["use_tls"] is True
    assert captured["start_tls"] is False


async def test_smtp_errors_become_delivery_errors(monkeypatch):
    async def failing_send(message, **kwargs):
        raise ConnectionRefusedError("nope")

    monkeypatch.setattr("app.notifications.smtp.aiosmtplib.send", failing_send)
    with pytest.raises(DeliveryError, match="SMTP"):
        await SmtpEmailSender(_settings(**SMTP)).send(to="u@example.com", subject="S", body="B")


def _twilio(handler, **extra) -> TwilioSmsSender:
    return TwilioSmsSender(_settings(**{**TWILIO, **extra}), transport=httpx.MockTransport(handler))


async def test_twilio_request_shape():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["form"] = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        return httpx.Response(201, json={"sid": "SM1"})

    await _twilio(handler).send(to="+380671234567", body="Hi there")
    assert seen["url"] == "https://api.twilio.com/2010-04-01/Accounts/AC123/Messages.json"
    assert seen["auth"].startswith("Basic ")
    assert seen["form"] == {"To": "+380671234567", "Body": "Hi there", "From": "+15005550006"}


async def test_twilio_prefers_messaging_service():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["form"] = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        return httpx.Response(201, json={})

    await _twilio(handler, twilio_messaging_service_sid="MG9").send(to="+380671234567", body="x")
    assert seen["form"]["MessagingServiceSid"] == "MG9"
    assert "From" not in seen["form"]


async def test_twilio_http_error_becomes_delivery_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=json.dumps({"message": "Invalid 'To' number"}))

    with pytest.raises(DeliveryError, match="400"):
        await _twilio(handler).send(to="+1", body="x")


async def test_twilio_network_error_becomes_delivery_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    with pytest.raises(DeliveryError, match="failed"):
        await _twilio(handler).send(to="+380671234567", body="x")

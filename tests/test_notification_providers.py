
import pytest

from app.config import Settings
from app.notifications.base import DeliveryError
from app.notifications.clicksend import ClickSendSmsSender
from app.notifications.console import ConsoleEmailSender, ConsoleSmsSender
from app.notifications.factory import build_senders
from app.notifications.smtp import SmtpEmailSender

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
CLICKSEND = {
    "sms_backend": "clicksend",
    "clicksend_username": "me@example.com",
    "clicksend_api_key": "tok",
}


def test_default_backends_are_console():
    senders = build_senders(_settings())
    assert isinstance(senders.email, ConsoleEmailSender)
    assert isinstance(senders.sms, ConsoleSmsSender)


def test_configured_backends_are_selected():
    senders = build_senders(_settings(**SMTP, **CLICKSEND))
    assert isinstance(senders.email, SmtpEmailSender)
    assert isinstance(senders.sms, ClickSendSmsSender)


def test_smtp_backend_requires_host_and_sender():
    with pytest.raises(ValueError, match="SMTP_HOST"):
        _settings(email_backend="smtp")


def test_secrets_are_not_printed():
    text = repr(_settings(**SMTP, **CLICKSEND))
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

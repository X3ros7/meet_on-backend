from email.message import EmailMessage

import aiosmtplib

from app.config import Settings
from app.notifications.base import DeliveryError


class SmtpEmailSender:
    def __init__(self, settings: Settings) -> None:
        self._host = settings.smtp_host
        self._port = settings.smtp_port
        self._username = settings.smtp_username or None
        self._password = (
            settings.smtp_password.get_secret_value() if settings.smtp_password else None
        )
        self._sender = settings.smtp_from
        self._starttls = settings.smtp_starttls
        self._use_tls = settings.smtp_use_tls

    def build_message(self, *, to: str, subject: str, body: str) -> EmailMessage:
        message = EmailMessage()
        message["From"] = self._sender
        message["To"] = to
        message["Subject"] = subject
        message.set_content(body)
        return message

    async def send(self, *, to: str, subject: str, body: str) -> None:
        message = self.build_message(to=to, subject=subject, body=body)
        try:
            await aiosmtplib.send(
                message,
                hostname=self._host,
                port=self._port,
                username=self._username,
                password=self._password if self._username else None,
                start_tls=self._starttls and not self._use_tls,
                use_tls=self._use_tls,
                timeout=20,
            )
        except (aiosmtplib.SMTPException, OSError) as exc:
            raise DeliveryError(f"SMTP error: {exc}") from exc

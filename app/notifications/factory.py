from app.config import Settings
from app.notifications.base import EmailSender, Senders, SmsSender
from app.notifications.clicksend import ClickSendSmsSender
from app.notifications.console import ConsoleEmailSender, ConsoleSmsSender
from app.notifications.smtp import SmtpEmailSender
from app.notifications.twilio import TwilioSmsSender


def build_senders(settings: Settings) -> Senders:
    email: EmailSender = (
        SmtpEmailSender(settings) if settings.email_backend == "smtp" else ConsoleEmailSender()
    )
    sms: SmsSender
    if settings.sms_backend == "twilio":
        sms = TwilioSmsSender(settings)
    elif settings.sms_backend == "clicksend":
        sms = ClickSendSmsSender(settings)
    else:
        sms = ConsoleSmsSender()
    return Senders(email=email, sms=sms)

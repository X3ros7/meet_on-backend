import logging

logger = logging.getLogger("meeton.notifications")


class ConsoleEmailSender:
    async def send(self, *, to: str, subject: str, body: str) -> None:
        logger.info("EMAIL to=%s subject=%r body=%r", to, subject, body)


class ConsoleSmsSender:
    async def send(self, *, to: str, body: str) -> None:
        logger.info("SMS to=%s body=%r", to, body)

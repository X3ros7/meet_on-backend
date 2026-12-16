import base64
import hashlib
import hmac
import json

import jwt

from app.config import Settings
from app.errors import invalid_webhook


def verify_webhook(settings: Settings, body: bytes, authorization: str | None) -> dict:
    if not authorization:
        raise invalid_webhook()
    token = authorization.removeprefix("Bearer ").strip()
    secret = settings.livekit_api_secret.get_secret_value() if settings.livekit_api_secret else ""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            issuer=settings.livekit_api_key,
            options={"require": ["iss"], "verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise invalid_webhook() from exc
    digest = base64.b64encode(hashlib.sha256(body).digest()).decode()
    if not hmac.compare_digest(str(claims.get("sha256", "")), digest):
        raise invalid_webhook()
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise invalid_webhook() from exc
    if not isinstance(payload, dict):
        raise invalid_webhook()
    return payload

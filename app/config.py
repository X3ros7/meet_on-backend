import json
from functools import lru_cache
from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 30
    login_max_attempts: int = 5
    login_window_seconds: int = 900
    cors_origins: Annotated[list[str], NoDecode] = ["*"]
    api_prefix: str = "/api"
    debug: bool = False
    app_name: str = "MeetOn"

    email_backend: Literal["console", "smtp"] = "console"
    sms_backend: Literal["console", "twilio", "clicksend"] = "console"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None
    smtp_starttls: bool = True
    smtp_use_tls: bool = False
    twilio_account_sid: str | None = None
    twilio_auth_token: SecretStr | None = None
    twilio_from_number: str | None = None
    twilio_messaging_service_sid: str | None = None
    clicksend_username: str | None = None
    clicksend_api_key: SecretStr | None = None
    clicksend_from: str | None = None

    livekit_url: str | None = None
    livekit_api_url: str | None = None
    livekit_api_key: str | None = None
    livekit_api_secret: SecretStr | None = None
    livekit_token_ttl_seconds: int = Field(default=7200, ge=60)

    worker_poll_interval_seconds: int = Field(default=15, ge=1)
    worker_batch_size: int = Field(default=50, ge=1)
    notification_max_attempts: int = Field(default=5, ge=1)
    sms_daily_limit: int = Field(default=20, ge=1)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        text = value.strip()
        if text.startswith("["):
            return json.loads(text)
        return [item.strip() for item in text.split(",") if item.strip()]

    @model_validator(mode="after")
    def check_notification_backends(self) -> Self:
        if self.email_backend == "smtp" and not (self.smtp_host and self.smtp_from):
            raise ValueError("SMTP_HOST and SMTP_FROM are required when EMAIL_BACKEND=smtp")
        if self.sms_backend == "clicksend" and not (
            self.clicksend_username and self.clicksend_api_key
        ):
            raise ValueError(
                "CLICKSEND_USERNAME and CLICKSEND_API_KEY are required when SMS_BACKEND=clicksend"
            )
        if self.sms_backend == "twilio":
            has_sender = self.twilio_from_number or self.twilio_messaging_service_sid
            if not (self.twilio_account_sid and self.twilio_auth_token and has_sender):
                raise ValueError(
                    "TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER "
                    "(or TWILIO_MESSAGING_SERVICE_SID) are required when SMS_BACKEND=twilio"
                )
        return self

    @model_validator(mode="after")
    def check_livekit(self) -> Self:
        provided = [
            bool(self.livekit_url),
            bool(self.livekit_api_key),
            bool(self.livekit_api_secret),
        ]
        if any(provided) and not all(provided):
            raise ValueError(
                "LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be set together"
            )
        if self.livekit_url and not self.livekit_url.startswith(("ws://", "wss://")):
            raise ValueError("LIVEKIT_URL must start with ws:// or wss://")
        return self

    @property
    def livekit_enabled(self) -> bool:
        return bool(self.livekit_url and self.livekit_api_key and self.livekit_api_secret)

    @property
    def livekit_server_url(self) -> str:
        if self.livekit_api_url:
            return self.livekit_api_url.rstrip("/")
        url = (self.livekit_url or "").rstrip("/")
        return url.replace("wss://", "https://", 1).replace("ws://", "http://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()

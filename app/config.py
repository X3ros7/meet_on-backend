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
    sms_backend: Literal["console", "twilio"] = "console"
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
        if self.sms_backend == "twilio":
            has_sender = self.twilio_from_number or self.twilio_messaging_service_sid
            if not (self.twilio_account_sid and self.twilio_auth_token and has_sender):
                raise ValueError(
                    "TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER "
                    "(or TWILIO_MESSAGING_SERVICE_SID) are required when SMS_BACKEND=twilio"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()

from enum import StrEnum

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode(StrEnum):
    invalid_credentials = "invalidCredentials"
    account_blocked = "accountBlocked"
    email_taken = "emailTaken"
    email_in_use = "emailInUse"
    not_authenticated = "notAuthenticated"
    forbidden = "forbidden"
    user_not_found = "userNotFound"
    conference_not_found = "conferenceNotFound"
    conference_not_started = "conferenceNotStarted"
    conference_ended = "conferenceEnded"
    event_not_found = "eventNotFound"
    end_before_start = "endBeforeStart"
    cannot_modify_self = "cannotModifySelf"
    too_many_attempts = "tooManyAttempts"
    phone_required = "phoneRequired"
    livekit_not_configured = "livekitNotConfigured"
    invalid_webhook = "invalidWebhook"
    validation = "validation"
    not_found = "notFound"
    server = "server"


class AppError(Exception):
    def __init__(self, status_code: int, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _body(code: ErrorCode, message: str, **extra: object) -> dict[str, object]:
    return {"message": message, "code": code.value, **extra}


async def _app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message))


async def _validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = [
        {"field": ".".join(str(p) for p in e["loc"][1:]), "message": e["msg"]} for e in exc.errors()
    ]
    first = errors[0] if errors else None
    message = (
        f"{first['field']}: {first['message']}" if first and first["field"] else "Invalid request"
    )
    return JSONResponse(
        status_code=422, content=_body(ErrorCode.validation, message, errors=errors)
    )


async def _http_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = ErrorCode.not_found if exc.status_code == 404 else ErrorCode.server
    return JSONResponse(
        status_code=exc.status_code,
        content=_body(code, str(exc.detail)),
        headers=getattr(exc, "headers", None),
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)


def invalid_credentials() -> AppError:
    return AppError(401, ErrorCode.invalid_credentials, "Invalid email or password")


def account_blocked() -> AppError:
    return AppError(403, ErrorCode.account_blocked, "Account is blocked")


def email_taken() -> AppError:
    return AppError(409, ErrorCode.email_taken, "Email is already registered")


def email_in_use() -> AppError:
    return AppError(409, ErrorCode.email_in_use, "Email is already used by another account")


def not_authenticated() -> AppError:
    return AppError(401, ErrorCode.not_authenticated, "Authentication required")


def forbidden() -> AppError:
    return AppError(403, ErrorCode.forbidden, "Not enough permissions")


def user_not_found() -> AppError:
    return AppError(404, ErrorCode.user_not_found, "User not found")


def conference_not_found() -> AppError:
    return AppError(404, ErrorCode.conference_not_found, "Conference not found")


def conference_not_started() -> AppError:
    return AppError(409, ErrorCode.conference_not_started, "Conference has not started yet")


def conference_ended() -> AppError:
    return AppError(409, ErrorCode.conference_ended, "Conference has already ended")


def event_not_found() -> AppError:
    return AppError(404, ErrorCode.event_not_found, "Event not found")


def end_before_start() -> AppError:
    return AppError(422, ErrorCode.end_before_start, "End must be after start")


def cannot_modify_self() -> AppError:
    return AppError(409, ErrorCode.cannot_modify_self, "You cannot do this to your own account")


def too_many_attempts() -> AppError:
    return AppError(429, ErrorCode.too_many_attempts, "Too many failed attempts, try again later")


def phone_required() -> AppError:
    return AppError(422, ErrorCode.phone_required, "Phone number is required for SMS notifications")


def livekit_not_configured() -> AppError:
    return AppError(503, ErrorCode.livekit_not_configured, "Video conferencing is not configured")


def invalid_webhook() -> AppError:
    return AppError(401, ErrorCode.invalid_webhook, "Invalid webhook signature")

import uuid

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.errors import account_blocked, invalid_credentials, not_authenticated
from app.models import User
from app.security import create_token, decode_token, hash_password, verify_password
from app.services import users as users_service
from app.services.rate_limit import LoginRateLimiter
from app.services.sessions import SessionStore

_DUMMY_HASH = hash_password("dummy-password-for-timing-equalization-1")


def _issue(
    settings: Settings, user_id: uuid.UUID, session_id: str, refresh_jti: str
) -> tuple[str, str]:
    access, _ = create_token(settings, user_id=user_id, session_id=session_id, token_type="access")
    refresh, _ = create_token(
        settings, user_id=user_id, session_id=session_id, token_type="refresh", jti=refresh_jti
    )
    return access, refresh


async def register(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    *,
    name: str,
    email: str,
    password: str,
) -> tuple[User, str, str]:
    user = await users_service.create_user(session, name=name, email=email, password=password)
    session_id, refresh_jti = await SessionStore(redis, settings).create()
    access, refresh = _issue(settings, user.id, session_id, refresh_jti)
    return user, access, refresh


async def login(
    session: AsyncSession,
    redis: Redis,
    settings: Settings,
    *,
    email: str,
    password: str,
    client_ip: str,
) -> tuple[User, str, str]:
    limiter = LoginRateLimiter(redis, settings.login_max_attempts, settings.login_window_seconds)
    identifier = f"{client_ip}:{email.strip().lower()}"
    await limiter.ensure_allowed(identifier)

    user = await users_service.get_by_email(session, email)
    password_ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not password_ok:
        await limiter.register_failure(identifier)
        raise invalid_credentials()
    if user.is_blocked:
        raise account_blocked()

    await limiter.reset(identifier)
    session_id, refresh_jti = await SessionStore(redis, settings).create()
    access, refresh = _issue(settings, user.id, session_id, refresh_jti)
    return user, access, refresh


async def refresh_tokens(
    session: AsyncSession, redis: Redis, settings: Settings, *, refresh_token: str
) -> tuple[str, str]:
    claims = decode_token(settings, refresh_token, "refresh")
    if claims is None:
        raise not_authenticated()
    store = SessionStore(redis, settings)
    current = await store.current_refresh_jti(claims.session_id)
    if current is None:
        raise not_authenticated()
    if current != claims.jti:
        await store.revoke(claims.session_id)
        raise not_authenticated()
    user = await users_service.get_by_id(session, claims.user_id)
    if user is None:
        await store.revoke(claims.session_id)
        raise not_authenticated()
    if user.is_blocked:
        await store.revoke(claims.session_id)
        raise account_blocked()
    new_jti = await store.rotate(claims.session_id)
    return _issue(settings, user.id, claims.session_id, new_jti)


async def logout(redis: Redis, settings: Settings, session_id: str) -> None:
    await SessionStore(redis, settings).revoke(session_id)

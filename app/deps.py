from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db import get_session
from app.errors import account_blocked, forbidden, not_authenticated
from app.livekit.client import LiveKitClient
from app.models import User
from app.redis import get_redis
from app.security import decode_token
from app.services import users as users_service
from app.services.sessions import SessionStore

SettingsDep = Annotated[Settings, Depends(get_settings)]
SessionDep = Annotated[AsyncSession, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]


def get_livekit(settings: SettingsDep) -> LiveKitClient:
    return LiveKitClient(settings)


LiveKitDep = Annotated[LiveKitClient, Depends(get_livekit)]

_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Principal:
    user: User
    session_id: str


async def get_principal(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: SettingsDep,
    session: SessionDep,
    redis: RedisDep,
) -> Principal:
    if credentials is None:
        raise not_authenticated()
    claims = decode_token(settings, credentials.credentials, "access")
    if claims is None:
        raise not_authenticated()
    if not await SessionStore(redis, settings).is_active(claims.session_id):
        raise not_authenticated()
    user = await users_service.get_by_id(session, claims.user_id)
    if user is None:
        raise not_authenticated()
    if user.is_blocked:
        raise account_blocked()
    return Principal(user=user, session_id=claims.session_id)


PrincipalDep = Annotated[Principal, Depends(get_principal)]


async def get_current_user(principal: PrincipalDep) -> User:
    return principal.user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_admin(user: CurrentUser) -> User:
    if not user.is_admin:
        raise forbidden()
    return user


AdminUser = Annotated[User, Depends(require_admin)]

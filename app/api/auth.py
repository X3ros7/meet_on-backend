from fastapi import APIRouter, Request, Response, status

from app.deps import PrincipalDep, RedisDep, SessionDep, SettingsDep
from app.schemas.auth import (
    AuthResponse,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenPairResponse,
)
from app.schemas.user import UserOut
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> AuthResponse:
    user, access, refresh = await auth_service.register(
        session, redis, settings, name=body.name, email=body.email, password=body.password
    )
    return AuthResponse(token=access, refresh_token=refresh, user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: SessionDep,
    redis: RedisDep,
    settings: SettingsDep,
) -> AuthResponse:
    user, access, refresh = await auth_service.login(
        session,
        redis,
        settings,
        email=body.email,
        password=body.password,
        client_ip=_client_ip(request),
    )
    return AuthResponse(token=access, refresh_token=refresh, user=UserOut.model_validate(user))


@router.post("/refresh", response_model=TokenPairResponse)
async def refresh(
    body: RefreshRequest, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> TokenPairResponse:
    access, new_refresh = await auth_service.refresh_tokens(
        session, redis, settings, refresh_token=body.refresh_token
    )
    return TokenPairResponse(token=access, refresh_token=new_refresh)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(principal: PrincipalDep, redis: RedisDep, settings: SettingsDep) -> Response:
    await auth_service.logout(redis, settings, principal.session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

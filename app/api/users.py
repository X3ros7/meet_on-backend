from fastapi import APIRouter, Response, status

from app.deps import CurrentUser, PrincipalDep, RedisDep, SessionDep, SettingsDep
from app.schemas.notification import NotificationSettingsOut, NotificationSettingsUpdate
from app.schemas.user import ProfileUpdate, UserOut
from app.services import auth as auth_service
from app.services import notifications as notifications_service
from app.services import users as users_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=UserOut)
async def get_me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.patch("/me", response_model=UserOut)
async def update_me(body: ProfileUpdate, user: CurrentUser, session: SessionDep) -> UserOut:
    updated = await users_service.update_profile(session, user, body)
    return UserOut.model_validate(updated)


@router.get("/me/notification-settings", response_model=NotificationSettingsOut)
async def get_notification_settings(user: CurrentUser) -> NotificationSettingsOut:
    return NotificationSettingsOut.model_validate(user)


@router.patch("/me/notification-settings", response_model=NotificationSettingsOut)
async def update_notification_settings(
    body: NotificationSettingsUpdate, user: CurrentUser, session: SessionDep
) -> NotificationSettingsOut:
    updated = await notifications_service.update_settings(session, user, body)
    return NotificationSettingsOut.model_validate(updated)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(
    principal: PrincipalDep, session: SessionDep, redis: RedisDep, settings: SettingsDep
) -> Response:
    await users_service.delete_user(session, principal.user)
    await auth_service.logout(redis, settings, principal.session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

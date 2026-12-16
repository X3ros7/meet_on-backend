from fastapi import APIRouter, Header, Request, Response, status

from app.deps import SessionDep, SettingsDep
from app.errors import livekit_not_configured
from app.livekit.webhook import verify_webhook
from app.services import conferences as conferences_service

router = APIRouter(prefix="/livekit", tags=["livekit"])


@router.post("/webhook", status_code=status.HTTP_204_NO_CONTENT)
async def livekit_webhook(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    authorization: str | None = Header(default=None),
) -> Response:
    if not settings.livekit_enabled:
        raise livekit_not_configured()
    payload = verify_webhook(settings, await request.body(), authorization)
    await conferences_service.apply_livekit_event(session, payload)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

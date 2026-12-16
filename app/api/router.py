from fastapi import APIRouter

from app.api import admin, auth, conferences, events, health, livekit, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(admin.router)
api_router.include_router(conferences.router)
api_router.include_router(events.router)
api_router.include_router(livekit.router)

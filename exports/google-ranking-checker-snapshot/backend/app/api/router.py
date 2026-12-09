"""Top-level API router."""

from fastapi import APIRouter

from app.api.chat import router as chat_router
from app.api.health import router as health_router
from app.api.tasks import activity_router, tasks_router
from app.api.website_analyzer import router as website_analyzer_router

api_router = APIRouter(prefix="/api")
api_router.include_router(health_router)
api_router.include_router(chat_router)
api_router.include_router(tasks_router)
api_router.include_router(activity_router)
api_router.include_router(website_analyzer_router)

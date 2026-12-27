"""Health check and root API endpoints."""

import time
from typing import Any, Dict
from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import settings
from app.services.connection_manager import manager

router = APIRouter(tags=["Health"])

START_TIME = time.time()


class HealthResponse(BaseModel):
    """Health check response payload schema."""
    status: str
    app: str
    version: str
    environment: str
    uptime_seconds: float
    active_websockets: int


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Check health and operational state of the backend service."""
    return HealthResponse(
        status="ok",
        app=settings.APP_NAME,
        version=settings.APP_VERSION,
        environment=settings.ENV,
        uptime_seconds=round(time.time() - START_TIME, 2),
        active_websockets=manager.connection_count,
    )


@router.get("/")
async def root_endpoint() -> Dict[str, Any]:
    """Root info endpoint."""
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs_url": "/docs",
        "health_url": "/health",
        "ws_url": "/ws",
    }

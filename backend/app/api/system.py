"""System API router for application lifecycle management and model diagnostics."""

import asyncio
import logging
import os
import platform
import secrets
import signal
import sys
from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Request, status
from pydantic import BaseModel

from app.audio.audio_manager import audio_manager
from app.core.config import settings
from app.services.connection_manager import manager as ws_manager
from app.services.model_service import SystemModelsResponse, model_service
from app.transcription.transcription_manager import transcription_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/system", tags=["System"])

# Internal shutdown state
_shutdown_in_progress = False
_server_instance = None


def set_server_instance(server) -> None:
    """Register the active Uvicorn server instance for graceful programmatic termination."""
    global _server_instance
    _server_instance = server


class ShutdownResponse(BaseModel):
    """Response returned upon initiating a system shutdown."""

    status: str
    message: str


class ModelDownloadRequest(BaseModel):
    """Payload to request explicit download of model assets."""

    category: Optional[str] = None  # None for all, or "vad", "transcription", "diarization"


class ModelInitializeRequest(BaseModel):
    """Payload to request explicit initialization and verification of model assets."""

    category: Optional[str] = None  # None for all, or "vad", "transcription", "diarization"


def _verify_shutdown_authorization(
    request: Request,
    x_callrizer_shutdown_token: Optional[str] = Header(None, alias="X-Callrizer-Shutdown-Token"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> None:
    """Validate that the shutdown request is from localhost and possesses the launch token."""
    # 1. Localhost verification
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        logger.warning("Rejected shutdown attempt from non-loopback host: %s", client_host)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: Shutdown requests are restricted to loopback host",
        )

    # 2. Extract token from custom header or Bearer authorization
    provided_token = x_callrizer_shutdown_token
    if not provided_token and authorization:
        parts = authorization.strip().split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided_token = parts[1]

    expected_token = settings.SHUTDOWN_TOKEN

    if not provided_token or not expected_token:
        logger.warning("Shutdown attempt rejected: missing authorization token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Missing shutdown authorization token",
        )

    # Constant-time comparison to prevent timing attacks
    if not secrets.compare_digest(provided_token.strip(), expected_token.strip()):
        logger.warning("Shutdown attempt rejected: invalid authorization token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unauthorized: Invalid shutdown authorization token",
        )


async def _execute_controlled_shutdown() -> None:
    """Execute graceful shutdown sequence after the HTTP response has been sent."""
    global _server_instance
    await asyncio.sleep(0.25)  # Allow HTTP response frame to transmit completely

    logger.info("Executing controlled background shutdown sequence...")

    # 1. Stop audio capture threads and release WASAPI/microphone devices
    try:
        audio_manager.stop()
        logger.info("Audio capture stopped cleanly")
    except Exception as exc:
        logger.error("Error stopping audio capture: %s", exc)

    # 2. Stop transcription and worker queues
    try:
        transcription_manager.stop()
        logger.info("Transcription pipelines stopped cleanly")
    except Exception as exc:
        logger.error("Error stopping transcription: %s", exc)

    # 3. Close all active WebSocket client connections
    try:
        await ws_manager.close_all(code=1001, reason="Server shutting down")
        logger.info("All WebSocket connections closed")
    except Exception as exc:
        logger.error("Error closing WebSockets: %s", exc)

    # 4. Remove session token file
    try:
        if settings.shutdown_token_file.exists():
            settings.shutdown_token_file.unlink()
            logger.info("Session token removed")
    except Exception as exc:
        logger.warning("Failed to remove session token file: %s", exc)

    # 5. Signal Uvicorn to exit
    if _server_instance is not None:
        logger.info("Signaling Uvicorn server to exit cleanly...")
        _server_instance.should_exit = True
    else:
        # In test runners or standalone scripts
        logger.info("No server instance registered (e.g. running under testclient). Shutdown completed.")


@router.post("/shutdown", response_model=ShutdownResponse)
async def shutdown(
    request: Request,
    x_callrizer_shutdown_token: Optional[str] = Header(None, alias="X-Callrizer-Shutdown-Token"),
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> ShutdownResponse:
    """Initiate a controlled, authorized application shutdown."""
    global _shutdown_in_progress

    _verify_shutdown_authorization(
        request=request,
        x_callrizer_shutdown_token=x_callrizer_shutdown_token,
        authorization=authorization,
    )

    if _shutdown_in_progress:
        return ShutdownResponse(
            status="shutting_down",
            message="Application shutdown is already in progress",
        )

    _shutdown_in_progress = True
    logger.info("Authorized shutdown request accepted. Scheduling application termination...")

    # Schedule shutdown task in background so response is transmitted first
    asyncio.create_task(_execute_controlled_shutdown())

    return ShutdownResponse(
        status="shutting_down",
        message="Application shutdown initiated successfully",
    )


class SystemInfoResponse(BaseModel):
    """Cross-platform runtime metadata for UI adaptation without OS-hardcoded copy."""

    app_name: str
    version: str
    environment: str
    platform: str
    os_label: str
    data_dir: str
    models_dir: str
    audio_backend_label: str
    audio_isolation_hint: str
    notification_label: str
    simulator_enabled: bool


@router.get("/info", response_model=SystemInfoResponse)
async def get_system_info() -> SystemInfoResponse:
    """Return platform-aware runtime metadata and capabilities."""
    plat = sys.platform
    if plat == "win32":
        os_label = "Windows"
        audio_backend_label = "Microphone & WASAPI Loopback"
        audio_isolation_hint = (
            "Choose the same output in your meeting app. CallRizer can hear other apps on that device. "
            "To isolate the call, route other apps to a different output in Windows Volume mixer."
        )
        notification_label = "Enable native Windows notifications"
    elif plat == "darwin":
        os_label = f"macOS {platform.mac_ver()[0]}".strip()
        audio_backend_label = "Microphone & CoreAudio Output"
        audio_isolation_hint = (
            "On macOS, CoreAudio does not expose direct system loopback. For isolated meeting audio, "
            "use the Chrome Google Meet companion extension or a virtual loopback device such as BlackHole."
        )
        notification_label = "Enable desktop notifications"
    else:
        os_label = platform.system() or "Linux"
        audio_backend_label = "Microphone & System Audio Loopback"
        audio_isolation_hint = (
            "Choose the same output used by your meeting app, or use the Chrome Google Meet companion "
            "extension to isolate a single browser call tab."
        )
        notification_label = "Enable desktop notifications"

    return SystemInfoResponse(
        app_name="CallRizer",
        version=settings.APP_VERSION,
        environment=settings.ENV,
        platform=plat,
        os_label=os_label,
        data_dir=str(settings.APP_DATA_DIR),
        models_dir=str(settings.MODELS_DIR),
        audio_backend_label=audio_backend_label,
        audio_isolation_hint=audio_isolation_hint,
        notification_label=notification_label,
        simulator_enabled=not settings.is_production,
    )


@router.get("/models", response_model=SystemModelsResponse)
async def get_models_status() -> SystemModelsResponse:
    """Retrieve structured inventory, readiness, and disk space for all AI model assets."""
    return model_service.get_status()


@router.post("/models/verify", response_model=SystemModelsResponse)
async def verify_models() -> SystemModelsResponse:
    """Explicitly verify and initialize model assets to confirm operational readiness."""
    return model_service.verify_all()


@router.post("/models/initialize", response_model=SystemModelsResponse)
async def initialize_models(payload: ModelInitializeRequest = ModelInitializeRequest()) -> SystemModelsResponse:
    """Explicitly initialize requested model assets in memory and test inference."""
    return model_service.initialize_models(payload.category)


@router.post("/models/download", response_model=SystemModelsResponse)
async def download_models(payload: ModelDownloadRequest = ModelDownloadRequest()) -> SystemModelsResponse:
    """Explicitly download requested model assets without silent background downloads."""
    return model_service.download_model(payload.category)


@router.get("/models/download/status")
async def get_download_status():
    """Retrieve real-time download progress and speed for active download jobs."""
    return model_service.download_job.model_dump()


@router.post("/models/reset", response_model=SystemModelsResponse)
async def reset_models_state() -> SystemModelsResponse:
    """Clean up temporary files and reset model error states."""
    return model_service.reset_model_state()


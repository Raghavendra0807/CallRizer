"""Callrizer Backend - FastAPI Application Entry Point."""

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.ai import router as ai_router
from app.api.attention import router as attention_router
from app.api.audio import router as audio_router
from app.api.diarization import router as diarization_router
from app.api.health import router as health_router
from app.api.intelligence import router as intelligence_router
from app.api.meet_capture import router as meet_capture_router
from app.api.system import router as system_router, set_server_instance
from app.api.transcription import router as transcription_router
from app.api.websocket import router as ws_router
from app.attention.attention_manager import attention_manager
from app.audio.audio_manager import audio_manager
from app.core.config import settings
from app.core.logging import logger
from app.core.local_access import DESKTOP_ORIGINS, LocalAccessMiddleware
from app.intelligence.intelligence_manager import intelligence_manager
from app.services.model_service import model_service
from app.transcription.transcription_manager import transcription_manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan event handler for startup and shutdown procedures."""
    logger.info(
        "Starting %s v%s (env: %s, binding: %s:%d)",
        settings.APP_NAME,
        settings.APP_VERSION,
        settings.ENV,
        settings.HOST,
        settings.PORT,
    )
    # Ensure application directories exist
    settings.ensure_directories()
    from app.services.preferences_store import read_preferences
    from app.intelligence.models import UserProfileConfig
    from app.attention.models import AttentionPreferences
    from pydantic import ValidationError
    saved = read_preferences()
    for key, model, update in [
        ("identity", UserProfileConfig, intelligence_manager.update_user_profile),
        ("attention", AttentionPreferences, attention_manager.update_preferences),
    ]:
        if key in saved:
            try:
                update(model.model_validate(saved[key]))
            except ValidationError as error:
                logger.warning("Invalid saved %s settings: %s", key, error)

    # Write session shutdown token to local AppData
    try:
        with open(settings.shutdown_token_file, "w", encoding="utf-8") as token_file:
            token_file.write(settings.SHUTDOWN_TOKEN.strip())
    except Exception as exc:
        logger.warning("Failed to write session token file: %s", exc)

    # Register the active asyncio event loop with managers for threadsafe WebSocket dispatches
    loop = asyncio.get_running_loop()
    audio_manager.set_event_loop(loop)
    transcription_manager.set_event_loop(loop)
    intelligence_manager.set_event_loop(loop)
    intelligence_manager.set_speaker_manager(transcription_manager.speaker_manager)
    attention_manager.set_event_loop(loop)
    intelligence_manager.set_attention_manager(attention_manager)
    model_service.set_event_loop(loop)

    yield

    logger.info("Shutting down %s cleanly", settings.APP_NAME)
    transcription_manager.stop()
    audio_manager.stop()

    # Clean up session token file
    try:
        if settings.shutdown_token_file.exists():
            settings.shutdown_token_file.unlink()
    except Exception:
        pass


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="Local desktop backend for Callrizer AI conversation assistant.",
        lifespan=lifespan,
    )

    # Restrict CORS to permitted origins (e.g. Tauri desktop app, localhost dev)
    app.add_middleware(LocalAccessMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(DESKTOP_ORIGINS) if settings.is_production else settings.CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Register API routers
    app.include_router(health_router)
    app.include_router(ws_router)
    app.include_router(audio_router)
    app.include_router(meet_capture_router)
    app.include_router(transcription_router)
    app.include_router(diarization_router)
    app.include_router(intelligence_router)
    app.include_router(attention_router)
    app.include_router(ai_router)
    app.include_router(system_router)

    return app


app = create_app()

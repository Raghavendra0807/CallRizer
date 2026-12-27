"""REST API router for speech transcription control, status, and telemetry."""

from fastapi import APIRouter, HTTPException, status
from app.core.config import settings
from app.core.logging import logger
from app.transcription.models import (
    TranscriptionMetricsResponse,
    TranscriptionStartRequest,
    TranscriptionStatusResponse,
)
from app.transcription.transcription_manager import transcription_manager
from app.transcription.parakeet_engine import PARAKEET_MODEL

router = APIRouter(prefix="/transcription", tags=["Transcription"])


@router.get("/status", response_model=TranscriptionStatusResponse)
def get_transcription_status() -> TranscriptionStatusResponse:
    """Retrieve operational status for microphone and system audio transcription pipelines."""
    return transcription_manager.get_status()


@router.post("/start", response_model=TranscriptionStatusResponse)
def start_transcription(req: TranscriptionStartRequest = TranscriptionStartRequest()) -> TranscriptionStatusResponse:
    """Initiate dual real-time speech transcription."""
    try:
        config_override = None
        excluded = {"microphone_id", "speaker_id"}
        if not req.model_size:
            excluded.add("model_size")
        updates = req.model_dump(exclude_unset=True, exclude=excluded)
        if settings.is_production:
            if req.language not in (None, "en") or req.model_size not in (None, PARAKEET_MODEL):
                raise HTTPException(status_code=422, detail="This release supports English transcription with Parakeet.")
            updates = {"model_size": PARAKEET_MODEL, "language": "en"}
        if updates:
            target = updates.get("model_size", transcription_manager.config.model_size)
            if target == PARAKEET_MODEL:
                if "language" in updates and updates["language"] != "en":
                    if req.model_size == PARAKEET_MODEL:
                        raise HTTPException(status_code=422, detail="Parakeet v2 requires English. Select Whisper for other languages.")
                    updates["model_size"] = "base"
                else:
                    updates["language"] = "en"
            config_override = transcription_manager.config.model_copy(update=updates)

        with transcription_manager.session_lock:
            devices = {name: value for name, value in {
                "microphone_id": req.microphone_id, "speaker_id": req.speaker_id,
            }.items() if value is not None}
            return transcription_manager.start(config_override=config_override, **devices)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Failed to start transcription: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to start transcription: {exc}",
        ) from exc


@router.post("/stop", response_model=TranscriptionStatusResponse)
def stop_transcription() -> TranscriptionStatusResponse:
    """Stop listening and discard the conversation."""
    try:
        return transcription_manager.stop_and_clear()[0]
    except Exception as exc:
        logger.error("Failed to stop transcription: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to stop transcription: {exc}",
        ) from exc


@router.get("/metrics", response_model=TranscriptionMetricsResponse)
def get_transcription_metrics() -> TranscriptionMetricsResponse:
    """Retrieve processing latency, queue backlog, and processed segment counts."""
    return transcription_manager.get_metrics()

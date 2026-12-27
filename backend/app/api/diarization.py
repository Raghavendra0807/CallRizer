"""REST API router for speaker management, renaming, and diarization telemetry."""

from typing import List
from fastapi import APIRouter, HTTPException, status

from app.core.logging import logger
from app.diarization.models import (
    DiarizationStatusResponse,
    Speaker,
    SpeakerUpdatePayload,
)
from app.transcription.transcription_manager import transcription_manager

router = APIRouter(tags=["Diarization"])


@router.get("/speakers", response_model=List[Speaker])
def list_speakers() -> List[Speaker]:
    """Retrieve all detected conversation participants in the current session."""
    return transcription_manager.speaker_manager.get_speakers()


@router.patch("/speakers/{speaker_id}", response_model=Speaker)
def rename_speaker(speaker_id: str, payload: SpeakerUpdatePayload) -> Speaker:
    """Assign or update a human-readable display name for an attributed speaker."""
    updated = transcription_manager.speaker_manager.rename_speaker(
        speaker_id=speaker_id,
        new_display_name=payload.display_name,
    )
    if not updated:
        logger.warning("Attempted to rename non-existent speaker: %s", speaker_id)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Speaker '{speaker_id}' not found in active session.",
        )
    return updated


@router.get("/diarization/status", response_model=DiarizationStatusResponse)
def get_diarization_status() -> DiarizationStatusResponse:
    """Retrieve operational state and metrics for the speaker diarization engine."""
    return transcription_manager.speaker_manager.get_status()


@router.post("/diarization/reset")
def reset_diarization() -> dict:
    """Reset all speaker clusters for a new conversation session."""
    transcription_manager.speaker_manager.reset()
    return {"status": "ok", "message": "Speaker clustering reset"}


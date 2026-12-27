"""REST endpoints for audio device enumeration, session control, and telemetry."""

from fastapi import APIRouter, HTTPException, status
from app.audio.devices import enumerate_audio_devices
from app.audio.audio_manager import audio_manager
from app.audio.models import (
    AudioCaptureStartRequest,
    AudioDeviceListResponse,
    AudioStatusResponse,
)
from app.core.logging import logger
from app.transcription.transcription_manager import transcription_manager

router = APIRouter(prefix="/audio", tags=["Audio"])


@router.get("/devices", response_model=AudioDeviceListResponse)
def get_audio_devices() -> AudioDeviceListResponse:
    """Enumerate all available physical microphones and system output devices."""
    try:
        return enumerate_audio_devices()
    except Exception as exc:
        logger.error("Failed to list audio devices: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Unable to enumerate audio devices: {exc}",
        ) from exc


@router.post("/start", response_model=AudioStatusResponse)
def start_capture(req: AudioCaptureStartRequest = AudioCaptureStartRequest()) -> AudioStatusResponse:
    """Start continuous dual audio capture for microphone and system loopback."""
    try:
        with transcription_manager.session_lock:
            return audio_manager.start(microphone_id=req.microphone_id, speaker_id=req.speaker_id)
    except Exception as exc:
        logger.error("Error starting audio capture: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to start audio capture: {exc}",
        ) from exc


@router.post("/stop", response_model=AudioStatusResponse)
def stop_capture() -> AudioStatusResponse:
    """Stop continuous audio capture session safely."""
    try:
        return transcription_manager.stop_and_clear()[1]
    except Exception as exc:
        logger.error("Error stopping audio capture: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to stop audio capture: {exc}",
        ) from exc


@router.get("/status", response_model=AudioStatusResponse)
def get_capture_status() -> AudioStatusResponse:
    """Retrieve current operational status of both capture streams."""
    return audio_manager.get_status()


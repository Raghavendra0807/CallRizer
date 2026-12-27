"""Pydantic data models for audio devices, capture state, and stream telemetry."""

from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, Field


class StreamState(str, Enum):
    """Lifecycle states of an audio capture stream."""
    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    ERROR = "error"


class AudioDeviceInfo(BaseModel):
    """Metadata describing a physical or virtual audio endpoint."""
    id: str = Field(..., description="Unique device identifier or WASAPI endpoint ID")
    name: str = Field(..., description="Human-readable device name")
    channels: int = Field(default=1, description="Native channel count")
    is_default: bool = Field(default=False, description="Whether this is the OS default device")
    is_loopback: bool = Field(default=False, description="Whether this device represents a loopback source")


class AudioDeviceListResponse(BaseModel):
    """Response containing lists of available input and output devices."""
    microphones: List[AudioDeviceInfo] = Field(default_factory=list)
    speakers: List[AudioDeviceInfo] = Field(default_factory=list)
    default_microphone_id: Optional[str] = None
    default_speaker_id: Optional[str] = None


class StreamStatus(BaseModel):
    """Operational status of an individual audio stream."""
    state: StreamState = StreamState.IDLE
    device_id: Optional[str] = None
    device_name: Optional[str] = None
    sample_rate: int = 16000
    channels: int = 1
    error: Optional[str] = None


class AudioStatusResponse(BaseModel):
    """Unified status response for both microphone and system audio streams."""
    active: bool = False
    microphone: StreamStatus = Field(default_factory=StreamStatus)
    system_audio: StreamStatus = Field(default_factory=StreamStatus)


class AudioCaptureStartRequest(BaseModel):
    """Request payload to initiate dual audio capture."""
    microphone_id: Optional[str] = Field(None, description="Selected microphone ID; defaults to system default")
    speaker_id: Optional[str] = Field(None, description="Selected speaker ID for loopback; defaults to system default")
    sample_rate: int = Field(default=16000, description="Internal target sample rate (default 16000 Hz)")


class AudioLevelData(BaseModel):
    """Calculated audio level telemetry for VU meters."""
    rms: float = Field(default=0.0, description="Root Mean Square amplitude (0.0 to 1.0)")
    peak: float = Field(default=0.0, description="Peak absolute sample value (0.0 to 1.0)")
    db: float = Field(default=-60.0, description="Decibel level relative to full scale (e.g. -60 dB to 0 dB)")


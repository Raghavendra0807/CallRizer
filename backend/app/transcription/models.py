"""Pydantic data models for speech segmentation, transcription, telemetry, and configuration."""

from enum import Enum
from typing import Any, Dict, List, Optional
import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class TranscriptionSource(str, Enum):
    """Origin of the audio stream being transcribed."""
    MICROPHONE = "microphone"
    SYSTEM_AUDIO = "system_audio"


class SegmentStatus(str, Enum):
    """Lifecycle status of a transcribed speech segment."""
    INTERIM = "interim"
    FINAL = "final"


class TranscriptionState(str, Enum):
    """Operational state of a transcription pipeline."""
    STOPPED = "stopped"
    INITIALIZING = "initializing"
    RUNNING = "running"
    ERROR = "error"


class TranscriptSegment(BaseModel):
    """Structured representation of a recognized utterance."""
    id: str = Field(..., description="Unique UUID for this segment")
    text: str = Field(..., description="Recognized speech text")
    source: str = Field(..., description="'microphone' or 'system_audio'")
    start_time: float = Field(..., description="Start timestamp in monotonic seconds")
    end_time: float = Field(..., description="End timestamp in monotonic seconds")
    created_at: float = Field(..., description="Epoch timestamp when the segment was finalized")
    duration: float = Field(..., description="Duration of speech in seconds")
    language: Optional[str] = Field(default=None, description="Recognized or configured language code")
    confidence: Optional[float] = Field(default=None, description="Average token probability / confidence if available")
    status: SegmentStatus = Field(default=SegmentStatus.FINAL, description="Interim vs Final status")
    speaker_id: Optional[str] = Field(default=None, description="Unique speaker ID (e.g. 'user', 'speaker_1')")
    speaker_display_name: Optional[str] = Field(default=None, description="User-friendly speaker label (e.g. 'You', 'Speaker 1')")
    speaker_confidence: Optional[float] = Field(default=None, description="Speaker attribution confidence score")
    attribution_status: str = Field(default="assigned", description="'assigned', 'unassigned', or 'manual'")
    bookmarked: bool = Field(default=False, description="True if user bookmarked this moment during the call")
    words: Optional[List[Dict[str, Any]]] = Field(default=None, description="Word-level timestamps and confidence")


class SpeechSegment:
    """Internal container for an accumulated contiguous audio utterance."""

    def __init__(
        self,
        audio: np.ndarray,
        source: str,
        start_time: float,
        end_time: float,
        sample_rate: int = 16000,
    ) -> None:
        self.audio = audio
        self.source = source
        self.start_time = start_time
        self.end_time = end_time
        self.sample_rate = sample_rate

    @property
    def duration(self) -> float:
        """Duration of speech in seconds."""
        return len(self.audio) / float(self.sample_rate)


class StreamTranscriptionStatus(BaseModel):
    """Operational state for a single audio stream's transcription pipeline."""
    state: TranscriptionState = TranscriptionState.STOPPED
    source: str = Field(..., description="'microphone' or 'system_audio'")
    model: str = "base"
    language: Optional[str] = None
    error: Optional[str] = None


class TranscriptionStatusResponse(BaseModel):
    """Unified status payload representing dual transcription streams."""
    active: bool = False
    microphone: StreamTranscriptionStatus
    system_audio: StreamTranscriptionStatus
    model_size: str = "base"
    device: str = "cpu"
    compute_type: str = "int8"


class TranscriptionMetrics(BaseModel):
    """Real-time processing latency and queue metrics."""
    source: str
    segments_processed: int = 0
    audio_seconds_processed: float = 0.0
    avg_latency_ms: float = 0.0
    last_latency_ms: float = 0.0
    queue_backlog: int = 0
    dropped_chunks: int = 0


class TranscriptionMetricsResponse(BaseModel):
    """Unified metrics response for both microphone and system audio streams."""
    microphone: TranscriptionMetrics
    system_audio: TranscriptionMetrics
    timestamp: float


class TranscriptionConfiguration(BaseModel):
    """Configuration options for VAD and faster-whisper inference."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    model_size: str = Field(default="base", description="Whisper model size (tiny, base, small, medium)")
    language: Optional[str] = Field(default=None, description="Language code (e.g. 'en') or None for auto-detect")
    device: str = Field(default="cpu", description="'cpu' or 'cuda'")
    compute_type: str = Field(default="int8", description="'int8', 'float32', or 'float16'")
    vad_threshold: float = Field(default=0.5, description="Speech probability threshold (0.0 to 1.0)")
    vad_min_speech_duration_ms: int = Field(default=250, description="Minimum duration in ms to treat as speech")
    vad_min_silence_duration_ms: int = Field(default=650, description="Minimum silence in ms to finalize a segment")
    max_speech_duration_s: float = Field(default=12.0, description="Maximum segment duration before forced split")
    queue_max_size: int = Field(default=100, description="Maximum bounded queue capacity for audio chunks")


class TranscriptionStartRequest(BaseModel):
    """Request payload for starting transcription."""
    model_size: Optional[str] = Field(default=None, description="Whisper model size")
    language: Optional[str] = Field(default=None, description="Language code or None for auto-detect")
    microphone_id: Optional[str] = Field(default=None, min_length=1, max_length=512)
    speaker_id: Optional[str] = Field(default=None, min_length=1, max_length=512)

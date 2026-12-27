"""Pydantic models for speaker diarization, attribution, clustering, and telemetry."""

from typing import List, Optional
from pydantic import BaseModel, Field


class Speaker(BaseModel):
    """Identity and statistics of a detected conversation participant."""
    id: str = Field(..., description="Unique speaker identifier (e.g. 'user', 'speaker_1')")
    display_name: str = Field(..., description="User-facing display name (e.g. 'You', 'Speaker 1', 'Alice')")
    is_local_user: bool = Field(default=False, description="True if this speaker is the local microphone user")
    first_seen: float = Field(..., description="Monotonic timestamp when first speech segment was detected")
    last_seen: float = Field(..., description="Monotonic timestamp of most recent speech segment")
    total_duration: float = Field(default=0.0, description="Cumulative speech duration in seconds")
    segment_count: int = Field(default=0, description="Total number of speech segments attributed to this speaker")
    attribution_method: str = Field(default="cluster", description="'user_stream', 'cluster', 'manual', or 'fallback'")


class SpeakerTurn(BaseModel):
    """Temporal boundary of speech attributed to a single speaker."""
    speaker_id: str = Field(..., description="Unique speaker ID")
    speaker_display_name: str = Field(..., description="Display name at the time of attribution")
    start_time: float = Field(..., description="Start timestamp in monotonic seconds")
    end_time: float = Field(..., description="End timestamp in monotonic seconds")
    confidence: float = Field(default=1.0, description="Confidence score of speaker attribution (0.0 to 1.0)")


class SpeakerUpdatePayload(BaseModel):
    """Payload for renaming an existing speaker."""
    display_name: str = Field(..., min_length=1, max_length=50, description="New display name for the speaker")


class DiarizationMetrics(BaseModel):
    """Performance telemetry for speaker embedding and clustering."""
    active_speakers: int = 0
    total_embeddings_extracted: int = 0
    avg_inference_ms: float = 0.0
    last_inference_ms: float = 0.0


class DiarizationStatusResponse(BaseModel):
    """Unified status payload representing diarization engine state and detected speakers."""
    active: bool = False
    speakers: List[Speaker] = Field(default_factory=list)
    total_speakers: int = 0
    metrics: DiarizationMetrics = Field(default_factory=DiarizationMetrics)


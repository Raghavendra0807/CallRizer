"""Central coordinator for speaker identities, attribution, and clustering."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Tuple

from app.diarization.clustering import OnlineSpeakerClustering
from app.diarization.embedding_engine import SpeakerEmbeddingEngine
from app.diarization.models import (
    DiarizationMetrics,
    DiarizationStatusResponse,
    Speaker,
)

if TYPE_CHECKING:
    from app.transcription.models import SpeechSegment

logger = logging.getLogger(__name__)


class SpeakerManager:
    """Manages conversation participants and attributes speech segments to speakers."""

    def __init__(
        self,
        embedding_engine: Optional[SpeakerEmbeddingEngine] = None,
        similarity_threshold: float = 0.52,
        on_speaker_detected: Optional[Callable[[Speaker], None]] = None,
        on_speaker_updated: Optional[Callable[[Speaker], None]] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._embedding_engine = embedding_engine or SpeakerEmbeddingEngine()
        self._clustering = OnlineSpeakerClustering(similarity_threshold=similarity_threshold)
        
        self._on_speaker_detected = on_speaker_detected
        self._on_speaker_updated = on_speaker_updated

        now = time.monotonic()
        # Pre-seed local user ("You")
        self._local_user = Speaker(
            id="user",
            display_name="You",
            is_local_user=True,
            first_seen=now,
            last_seen=now,
            total_duration=0.0,
            segment_count=0,
            attribution_method="user_stream",
        )

        # Fallback unknown speaker representation
        self._unknown_speaker = Speaker(
            id="unknown",
            display_name="Unknown Speaker",
            is_local_user=False,
            first_seen=now,
            last_seen=now,
            total_duration=0.0,
            segment_count=0,
            attribution_method="fallback",
        )
        self._unknown_used = False

    def reset(self) -> None:
        """Reset session state while preserving the local user."""
        with self._lock:
            self._clustering.reset()
            now = time.monotonic()
            self._local_user.total_duration = 0.0
            self._local_user.segment_count = 0
            self._local_user.first_seen = now
            self._local_user.last_seen = now
            
            self._unknown_speaker.total_duration = 0.0
            self._unknown_speaker.segment_count = 0
            self._unknown_speaker.first_seen = now
            self._unknown_speaker.last_seen = now
            self._unknown_used = False
        logger.info("SpeakerManager state reset for new session.")

    def attribute_segment(
        self,
        segment: "SpeechSegment",
    ) -> Tuple[str, str, float, str]:
        """Attribute a speech segment to a speaker.

        Args:
            segment: Accumulated SpeechSegment containing audio and metadata.

        Returns:
            Tuple of (speaker_id, display_name, confidence, attribution_status).
            attribution_status is 'assigned' or 'unassigned'.
        """
        source = str(getattr(segment, "source", segment)).lower()
        now = time.monotonic()

        # 1. Microphone stream is always attributed to the local user
        if "mic" in source:
            with self._lock:
                self._local_user.total_duration += segment.duration
                self._local_user.segment_count += 1
                self._local_user.last_seen = now
                return (
                    self._local_user.id,
                    self._local_user.display_name,
                    1.0,
                    "assigned",
                )

        # 2. System audio stream: Differentiate remote participants via CAM++ embeddings
        if not self._embedding_engine.is_available:
            return self._attribute_unknown(segment, now)

        embedding = self._embedding_engine.extract_embedding(segment.audio, segment.sample_rate)
        if embedding is None:
            return self._attribute_unknown(segment, now)

        # Classify or create speaker cluster
        speaker_id, display_name, confidence, is_new = self._clustering.predict_or_create(
            embedding=embedding,
            duration=segment.duration,
            timestamp=segment.start_time,
        )

        with self._lock:
            # If a new speaker was discovered, notify listeners
            if is_new and self._on_speaker_detected:
                cluster = self._clustering.get_cluster(speaker_id)
                if cluster:
                    spk_model = Speaker(
                        id=cluster.speaker_id,
                        display_name=cluster.display_name,
                        is_local_user=False,
                        first_seen=cluster.first_seen,
                        last_seen=cluster.last_seen,
                        total_duration=cluster.total_duration,
                        segment_count=cluster.segment_count,
                        attribution_method="cluster",
                    )
                    try:
                        self._on_speaker_detected(spk_model)
                    except Exception as e:
                        logger.error("Error in on_speaker_detected callback: %s", e)

        return (
            speaker_id,
            display_name,
            round(float(confidence), 3),
            "assigned",
        )

    def _attribute_unknown(self, segment: SpeechSegment, now: float) -> Tuple[str, str, float, str]:
        """Attribute to fallback unknown speaker."""
        with self._lock:
            self._unknown_used = True
            self._unknown_speaker.total_duration += segment.duration
            self._unknown_speaker.segment_count += 1
            self._unknown_speaker.last_seen = now
            return (
                self._unknown_speaker.id,
                self._unknown_speaker.display_name,
                0.0,
                "unassigned",
            )

    def rename_speaker(self, speaker_id: str, new_display_name: str) -> Optional[Speaker]:
        """Update display name for a speaker and return updated model."""
        new_name = new_display_name.strip()
        if not new_name:
            return None

        updated_model: Optional[Speaker] = None

        with self._lock:
            if speaker_id == self._local_user.id:
                self._local_user.display_name = new_name
                updated_model = self._local_user.model_copy()
            elif speaker_id == self._unknown_speaker.id:
                self._unknown_speaker.display_name = new_name
                updated_model = self._unknown_speaker.model_copy()
            else:
                success = self._clustering.rename_speaker(speaker_id, new_name)
                if success:
                    cluster = self._clustering.get_cluster(speaker_id)
                    if cluster:
                        updated_model = Speaker(
                            id=cluster.speaker_id,
                            display_name=cluster.display_name,
                            is_local_user=False,
                            first_seen=cluster.first_seen,
                            last_seen=cluster.last_seen,
                            total_duration=cluster.total_duration,
                            segment_count=cluster.segment_count,
                            attribution_method="cluster",
                        )

            if updated_model and self._on_speaker_updated:
                try:
                    self._on_speaker_updated(updated_model)
                except Exception as e:
                    logger.error("Error in on_speaker_updated callback: %s", e)

        return updated_model

    def get_speakers(self) -> List[Speaker]:
        """Return all active speakers in the current session."""
        with self._lock:
            speakers: List[Speaker] = [self._local_user.model_copy()]

            for cluster in self._clustering.get_all_clusters():
                speakers.append(
                    Speaker(
                        id=cluster.speaker_id,
                        display_name=cluster.display_name,
                        is_local_user=False,
                        first_seen=cluster.first_seen,
                        last_seen=cluster.last_seen,
                        total_duration=round(cluster.total_duration, 2),
                        segment_count=cluster.segment_count,
                        attribution_method="cluster",
                    )
                )

            if self._unknown_used:
                speakers.append(self._unknown_speaker.model_copy())

            return speakers

    def get_speaker(self, speaker_id: str) -> Optional[Speaker]:
        """Get a specific speaker by ID."""
        for spk in self.get_speakers():
            if spk.id == speaker_id:
                return spk
        return None

    def get_status(self) -> DiarizationStatusResponse:
        """Produce full status and metrics."""
        with self._lock:
            speakers = self.get_speakers()
            emb_metrics = self._embedding_engine.metrics
            metrics = DiarizationMetrics(
                active_speakers=len(speakers),
                total_embeddings_extracted=emb_metrics.get("inference_count", 0),
                avg_inference_ms=emb_metrics.get("avg_inference_ms", 0.0),
                last_inference_ms=emb_metrics.get("last_inference_ms", 0.0),
            )
            return DiarizationStatusResponse(
                active=self._embedding_engine.is_available,
                speakers=speakers,
                total_speakers=len(speakers),
                metrics=metrics,
            )

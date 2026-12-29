"""Online incremental speaker clustering using cosine similarity on CAM++ embeddings."""

import logging
import threading
import time
from typing import Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)


class SpeakerCluster:
    """Represents a speaker profile with a running centroid embedding."""

    def __init__(
        self,
        speaker_id: str,
        display_name: str,
        initial_embedding: np.ndarray,
        duration: float,
        timestamp: float,
    ) -> None:
        self.speaker_id = speaker_id
        self.display_name = display_name
        self.centroid = initial_embedding.copy()
        self.segment_count = 1
        self.total_duration = duration
        self.first_seen = timestamp
        self.last_seen = timestamp

    def update(self, embedding: np.ndarray, duration: float, timestamp: float, alpha: float = 0.85) -> None:
        """Update cluster centroid with exponential moving average and L2 normalization."""
        self.segment_count += 1
        self.total_duration += duration
        self.last_seen = timestamp

        # Exponential moving average
        updated = alpha * self.centroid + (1.0 - alpha) * embedding
        norm = np.linalg.norm(updated)
        if norm > 1e-10:
            self.centroid = (updated / norm).astype(np.float32)


class OnlineSpeakerClustering:
    """Session-scoped online agglomerative/nearest-centroid speaker clustering."""

    def __init__(
        self,
        similarity_threshold: float = 0.52,
        centroid_update_alpha: float = 0.85,
        min_update_duration: float = 0.5,
    ) -> None:
        """
        Args:
            similarity_threshold: Minimum cosine similarity to match an existing speaker cluster.
            centroid_update_alpha: EMA weight for existing centroid (0.0 to 1.0).
            min_update_duration: Minimum utterance length in seconds required to update centroid.
        """
        self.similarity_threshold = similarity_threshold
        self.centroid_update_alpha = centroid_update_alpha
        self.min_update_duration = min_update_duration
        
        self._lock = threading.Lock()
        self._clusters: Dict[str, SpeakerCluster] = {}
        self._speaker_counter = 0

    def reset(self) -> None:
        """Clear all speaker clusters and reset counters for a new session."""
        with self._lock:
            self._clusters.clear()
            self._speaker_counter = 0
        logger.info("Speaker clustering state reset.")

    @property
    def speaker_count(self) -> int:
        """Number of active speaker clusters."""
        with self._lock:
            return len(self._clusters)

    def get_cluster(self, speaker_id: str) -> Optional[SpeakerCluster]:
        """Retrieve a speaker cluster by ID."""
        with self._lock:
            return self._clusters.get(speaker_id)

    def get_all_clusters(self) -> List[SpeakerCluster]:
        """Return a copy of all current speaker clusters."""
        with self._lock:
            return list(self._clusters.values())

    def rename_speaker(self, speaker_id: str, new_display_name: str) -> bool:
        """Rename an existing speaker's display name."""
        with self._lock:
            cluster = self._clusters.get(speaker_id)
            if cluster is None:
                return False
            cluster.display_name = new_display_name.strip()
            return True

    def predict_or_create(
        self,
        embedding: np.ndarray,
        duration: float,
        timestamp: Optional[float] = None,
    ) -> Tuple[str, str, float, bool]:
        """Classify an embedding into an existing speaker cluster or create a new one.

        Args:
            embedding: L2-normalized 1D float32 array.
            duration: Utterance duration in seconds.
            timestamp: Monotonic timestamp of the segment. Defaults to current monotonic time.

        Returns:
            Tuple of (speaker_id, display_name, confidence, is_new_speaker).
        """
        ts = timestamp if timestamp is not None else time.monotonic()

        with self._lock:
            if not self._clusters:
                # First speaker in the session
                self._speaker_counter += 1
                speaker_id = f"speaker_{self._speaker_counter}"
                display_name = f"Speaker {self._speaker_counter}"
                self._clusters[speaker_id] = SpeakerCluster(
                    speaker_id=speaker_id,
                    display_name=display_name,
                    initial_embedding=embedding,
                    duration=duration,
                    timestamp=ts,
                )
                logger.info("Initialized first speaker cluster: %s (%s)", speaker_id, display_name)
                return speaker_id, display_name, 1.0, True

            # Compute cosine similarity against all existing cluster centroids
            best_id: Optional[str] = None
            best_similarity = -1.0

            for spk_id, cluster in self._clusters.items():
                if cluster.centroid.shape != embedding.shape:
                    continue
                sim = float(np.dot(embedding, cluster.centroid))
                if sim > best_similarity:
                    best_similarity = sim
                    best_id = spk_id

            # Determine whether best match exceeds similarity threshold
            if best_id is not None and best_similarity >= self.similarity_threshold:
                cluster = self._clusters[best_id]
                if duration >= self.min_update_duration:
                    cluster.update(
                        embedding=embedding,
                        duration=duration,
                        timestamp=ts,
                        alpha=self.centroid_update_alpha,
                    )
                else:
                    cluster.segment_count += 1
                    cluster.total_duration += duration
                    cluster.last_seen = ts

                return cluster.speaker_id, cluster.display_name, max(0.0, min(1.0, best_similarity)), False

            # Similarity is below threshold: Create a new speaker
            self._speaker_counter += 1
            new_id = f"speaker_{self._speaker_counter}"
            new_display = f"Speaker {self._speaker_counter}"
            self._clusters[new_id] = SpeakerCluster(
                speaker_id=new_id,
                display_name=new_display,
                initial_embedding=embedding,
                duration=duration,
                timestamp=ts,
            )
            logger.info(
                "Created new speaker cluster: %s (%s) with max_similarity=%.3f (threshold=%.2f)",
                new_id,
                new_display,
                best_similarity,
                self.similarity_threshold,
            )
            # Confidence for a new cluster can be 1.0 or 1 - best_similarity
            return new_id, new_display, max(0.0, min(1.0, 1.0 - max(0.0, best_similarity))), True


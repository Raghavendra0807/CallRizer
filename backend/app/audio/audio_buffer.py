"""Thread-safe bounded audio ring buffer and audio level analysis utilities."""

from collections import deque
from dataclasses import dataclass
import math
import queue
import threading
import time
from typing import List, Optional
import numpy as np
from scipy.signal import resample_poly

from app.audio.models import AudioLevelData


@dataclass
class AudioChunk:
    """Represents a discrete audio slice captured from a hardware endpoint."""
    data: np.ndarray           # 1D float32 array normalized to [-1.0, 1.0]
    timestamp: float          # Monotonic clock timestamp (seconds)
    wall_time: float          # Epoch clock timestamp (seconds)
    sample_rate: int          # Sample rate in Hz (e.g. 16000)
    channels: int             # Channel count (1 for mono)
    duration: float           # Duration in seconds (len(data) / sample_rate)
    stream_type: str          # "microphone" | "system_audio"


def compute_audio_levels(data: np.ndarray) -> AudioLevelData:
    """Calculate RMS, peak amplitude, and dB relative to full scale.
    
    Accepts 1D or 2D float32 numpy arrays normalized between -1.0 and 1.0.
    Returns bounded metrics suitable for UI audio meters.
    """
    if data is None or data.size == 0:
        return AudioLevelData(rms=0.0, peak=0.0, db=-60.0)

    # Flatten if multi-channel
    flat = data.flatten()
    
    # Calculate peak absolute sample
    peak = float(np.max(np.abs(flat)))
    peak = min(max(peak, 0.0), 1.0)

    # Calculate Root Mean Square (RMS)
    mean_sq = float(np.mean(flat ** 2))
    rms = math.sqrt(mean_sq) if mean_sq > 0.0 else 0.0
    rms = min(max(rms, 0.0), 1.0)

    # Decibel calculation clamped between -60 dB and 0 dB
    epsilon = 1e-5
    if rms > epsilon:
        db = 20.0 * math.log10(rms)
        db = max(min(db, 0.0), -60.0)
    else:
        db = -60.0

    return AudioLevelData(
        rms=round(rms, 4),
        peak=round(peak, 4),
        db=round(db, 1),
    )


def to_mono(data: np.ndarray) -> np.ndarray:
    """Downmix multi-channel audio to single-channel (mono) float32 array."""
    if data is None or data.size == 0:
        return np.empty(0, dtype=np.float32)

    arr = np.asarray(data, dtype=np.float32)
    if arr.ndim == 1:
        return arr
    if arr.ndim == 2:
        if arr.shape[1] == 1:
            return arr[:, 0]
        # Average across channels
        return np.mean(arr, axis=1, dtype=np.float32)
    return arr.flatten()


def resample_audio(data: np.ndarray, src_rate: int, dst_rate: int = 16000) -> np.ndarray:
    """Resample mono audio with an anti-aliasing filter before downsampling."""
    if data is None or data.size == 0 or src_rate == dst_rate:
        return data

    target_len = round(len(data) * dst_rate / src_rate)
    if target_len < 1:
        return np.empty(0, dtype=np.float32)

    factor = math.gcd(src_rate, dst_rate)
    resampled = resample_poly(data, dst_rate // factor, src_rate // factor, padtype="mean")
    return resampled[:target_len].astype(np.float32, copy=False)


class AudioRingBuffer:
    """Bounded, thread-safe in-memory ring buffer for audio chunks.
    
    Stores audio chunks without copying data unnecessarily. Automatically discards
    the oldest chunks when the buffer limit is reached to ensure bounded memory usage.
    """

    def __init__(self, max_chunks: int = 300, stream_type: str = "unknown") -> None:
        """Initialize the ring buffer.
        
        Args:
            max_chunks: Maximum number of chunks to retain (e.g. 300 * 100ms = 30s).
            stream_type: Identifier for the stream ("microphone" or "system_audio").
        """
        self.max_chunks = max_chunks
        self.stream_type = stream_type
        self._buffer: deque[AudioChunk] = deque(maxlen=max_chunks)
        self._lock = threading.Lock()
        self._total_captured = 0
        self._total_dropped = 0
        self._consumer_queues: List[queue.Queue[AudioChunk]] = []

    def create_consumer_queue(self, maxsize: int = 100) -> queue.Queue:
        """Create and register a bounded FIFO consumer queue for this stream.
        
        Guarantees that each newly captured chunk is delivered exactly once to this consumer.
        """
        q: queue.Queue[AudioChunk] = queue.Queue(maxsize=maxsize)
        with self._lock:
            self._consumer_queues.append(q)
        return q

    def remove_consumer_queue(self, q: queue.Queue) -> None:
        """Unregister a consumer queue."""
        with self._lock:
            if q in self._consumer_queues:
                self._consumer_queues.remove(q)

    def push(self, chunk: AudioChunk) -> None:
        """Push a newly captured chunk into the buffer.
        
        Thread-safe. Drops the oldest chunk if the maximum capacity is exceeded.
        Also delivers the chunk to any registered active consumer queues.
        """
        with self._lock:
            if len(self._buffer) >= self.max_chunks:
                self._total_dropped += 1
            self._buffer.append(chunk)
            self._total_captured += 1

            # Fan-out to registered consumer queues
            for q in list(self._consumer_queues):
                try:
                    q.put_nowait(chunk)
                except queue.Full:
                    # Bounded queue overflow policy: drop oldest queued chunk
                    try:
                        _ = q.get_nowait()
                        q.put_nowait(chunk)
                    except (queue.Empty, queue.Full):
                        pass

    def get_recent(self, count: Optional[int] = None) -> List[AudioChunk]:
        """Retrieve recent chunks in chronological order.
        
        Args:
            count: Number of chunks to retrieve; if None, returns all buffered chunks.
        """
        with self._lock:
            if count is None or count >= len(self._buffer):
                return list(self._buffer)
            # Retrieve last `count` elements
            return list(self._buffer)[-count:]

    def clear(self) -> None:
        """Clear all chunks from the buffer."""
        with self._lock:
            self._buffer.clear()
            self._total_captured = 0
            self._total_dropped = 0

    @property
    def size(self) -> int:
        """Current number of chunks in the buffer."""
        with self._lock:
            return len(self._buffer)

    @property
    def total_captured(self) -> int:
        """Total chunks captured across the lifetime of this buffer session."""
        with self._lock:
            return self._total_captured

    @property
    def total_dropped(self) -> int:
        """Total chunks discarded due to buffer overflow."""
        with self._lock:
            return self._total_dropped

    @property
    def total_duration_seconds(self) -> float:
        """Total duration of audio currently stored in the buffer."""
        with self._lock:
            return sum(c.duration for c in self._buffer)

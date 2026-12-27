"""Speech segmenter for grouping incoming continuous audio chunks into discrete utterances."""

from collections import deque
import threading
from typing import List, Optional
import numpy as np

from app.audio.audio_buffer import AudioChunk
from app.core.logging import logger
from app.transcription.models import SpeechSegment
from app.transcription.vad import SileroVAD


class SpeechSegmenter:
    """Stateful utterance segmenter for an individual audio stream.
    
    Uses Silero VAD to detect speech transitions, bridges natural conversational pauses,
    maintains pre-speech padding to protect leading phonemes, and emits finalized
    SpeechSegment objects ready for transcription.
    """

    def __init__(
        self,
        source: str,
        vad_threshold: float = 0.5,
        min_speech_duration_ms: int = 250,
        min_silence_duration_ms: int = 650,
        max_speech_duration_s: float = 12.0,
    ) -> None:
        self.source = source
        self.vad = SileroVAD(threshold=vad_threshold)
        self.min_speech_duration = min_speech_duration_ms / 1000.0
        self.min_silence_duration = min_silence_duration_ms / 1000.0
        self.max_speech_duration = max_speech_duration_s

        self._lock = threading.Lock()
        self._in_speech = False
        self._accumulated_chunks: List[AudioChunk] = []
        self._speech_start_time: Optional[float] = None
        self._speech_end_time: Optional[float] = None
        self._silence_duration: float = 0.0
        self._pre_speech_duration = 0.0

        # Both capture engines emit 100ms chunks. Keep quiet leading syllables
        # when the VAD confidence takes several frames to cross the threshold.
        self._pre_speech_buffer: deque[AudioChunk] = deque(maxlen=6)

    def process_chunk(self, chunk: AudioChunk) -> Optional[SpeechSegment]:
        """Process an audio chunk through VAD and return a SpeechSegment if an utterance is complete.
        
        Thread-safe.
        """
        with self._lock:
            is_speech, _, _ = self.vad.process_chunk(chunk.data)

            if is_speech:
                if not self._in_speech:
                    # Speech onset detected
                    self._in_speech = True
                    self._silence_duration = 0.0

                    # Prepend pre-speech padding
                    padded_chunks = list(self._pre_speech_buffer)
                    self._pre_speech_duration = sum(c.duration for c in padded_chunks)
                    self._pre_speech_buffer.clear()
                    
                    if padded_chunks:
                        self._speech_start_time = padded_chunks[0].timestamp
                        self._accumulated_chunks = padded_chunks + [chunk]
                    else:
                        self._speech_start_time = chunk.timestamp
                        self._accumulated_chunks = [chunk]

                    self._speech_end_time = chunk.timestamp + chunk.duration
                else:
                    # Ongoing speech continuation
                    self._accumulated_chunks.append(chunk)
                    self._silence_duration = 0.0
                    self._speech_end_time = chunk.timestamp + chunk.duration

                    # Enforce maximum segment duration boundary
                    total_cur_duration = sum(c.duration for c in self._accumulated_chunks)
                    if total_cur_duration >= self.max_speech_duration:
                        logger.info(
                            "Max speech duration reached (%.1fs) on %s; forcing segment finalization",
                            total_cur_duration,
                            self.source,
                        )
                        return self._finalize_segment()

                return None

            else:
                # Silence / non-speech detected
                if self._in_speech:
                    self._silence_duration += chunk.duration
                    self._accumulated_chunks.append(chunk)

                    # Check if silence duration exceeds the pause threshold
                    if self._silence_duration >= self.min_silence_duration:
                        return self._finalize_segment()
                else:
                    # Retain chunk in pre-speech buffer for leading consonant capture
                    self._pre_speech_buffer.append(chunk)

                return None

    def _finalize_segment(self) -> Optional[SpeechSegment]:
        """Package accumulated chunks into a finalized SpeechSegment and reset state."""
        if not self._accumulated_chunks:
            self._reset_speech_state()
            return None

        # Padding cannot turn a short noise burst into a valid utterance.
        total_duration = sum(c.duration for c in self._accumulated_chunks)
        net_speech_duration = total_duration - self._silence_duration - self._pre_speech_duration

        if net_speech_duration < self.min_speech_duration:
            # Noise burst or mic tap shorter than threshold; discard
            self._reset_speech_state()
            return None

        # Concatenate audio chunks
        concatenated_audio = np.concatenate([c.data for c in self._accumulated_chunks])
        sample_rate = self._accumulated_chunks[0].sample_rate
        start_time = self._accumulated_chunks[0].timestamp
        end_time = self._speech_end_time if self._speech_end_time is not None else start_time + total_duration

        segment = SpeechSegment(
            audio=concatenated_audio,
            source=self.source,
            start_time=start_time,
            end_time=end_time,
            sample_rate=sample_rate,
        )

        self._reset_speech_state()
        return segment

    def _reset_speech_state(self) -> None:
        self._in_speech = False
        self._accumulated_chunks.clear()
        self._speech_start_time = None
        self._speech_end_time = None
        self._silence_duration = 0.0
        self._pre_speech_duration = 0.0

    def flush(self) -> Optional[SpeechSegment]:
        """Flush any currently accumulated speech segment (e.g. at stream stop)."""
        with self._lock:
            if self._in_speech and self._accumulated_chunks:
                return self._finalize_segment()
            self._reset_speech_state()
            return None

    def reset(self) -> None:
        """Reset segmenter and internal VAD state completely."""
        with self._lock:
            self._reset_speech_state()
            self._pre_speech_buffer.clear()
            self.vad.reset()


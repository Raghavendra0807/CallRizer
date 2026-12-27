"""Independent stream processor handling chunk ingestion, VAD segmentation, and Whisper transcription."""

import queue
import threading
import time
from typing import Any, Callable, Optional

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer
from app.core.logging import logger
from app.transcription.models import (
    StreamTranscriptionStatus,
    TranscriptSegment,
    TranscriptionConfiguration,
    TranscriptionMetrics,
    TranscriptionState,
)
from app.transcription.speech_segmenter import SpeechSegmenter
from app.transcription.parakeet_engine import ParakeetEngine
from app.transcription.whisper_engine import WhisperEngine


class StreamProcessor:
    """Consumes audio chunks from an AudioRingBuffer, runs VAD segmentation, and generates transcripts."""

    def __init__(
        self,
        source: str,
        buffer: AudioRingBuffer,
        whisper_engine: WhisperEngine | ParakeetEngine,
        config: TranscriptionConfiguration,
        speaker_manager: Optional[Any] = None,
        on_transcript: Optional[Callable[[TranscriptSegment], None]] = None,
        on_status_change: Optional[Callable[[StreamTranscriptionStatus], None]] = None,
        on_error: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        self.source = source
        self.buffer = buffer
        self.whisper_engine = whisper_engine
        self.config = config
        self.speaker_manager = speaker_manager
        self.on_transcript = on_transcript
        self.on_status_change = on_status_change
        self.on_error = on_error

        self.segmenter = SpeechSegmenter(
            source=self.source,
            vad_threshold=config.vad_threshold,
            min_speech_duration_ms=config.vad_min_speech_duration_ms,
            min_silence_duration_ms=config.vad_min_silence_duration_ms,
            max_speech_duration_s=config.max_speech_duration_s,
        )

        self._status = StreamTranscriptionStatus(
            state=TranscriptionState.STOPPED,
            source=self.source,
            model=config.model_size,
            language=config.language,
        )
        self._metrics = TranscriptionMetrics(source=self.source)

        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._consumer_queue: Optional[queue.Queue[AudioChunk]] = None
        self._lock = threading.Lock()
        self._publication_lock = threading.Lock()

    @property
    def status(self) -> StreamTranscriptionStatus:
        """Current operational status snapshot."""
        with self._lock:
            return self._status.model_copy()

    @property
    def metrics(self) -> TranscriptionMetrics:
        """Current performance telemetry snapshot."""
        with self._lock:
            m = self._metrics.model_copy()
            if self._consumer_queue:
                m.queue_backlog = self._consumer_queue.qsize()
            return m

    def _set_status(self, state: TranscriptionState, error: Optional[str] = None) -> None:
        with self._lock:
            self._status.state = state
            self._status.error = error
            current_status = self._status.model_copy()

        logger.info("StreamProcessor [%s] status changed to %s (error: %s)", self.source, state, error)
        if self.on_status_change:
            try:
                self.on_status_change(current_status)
            except Exception as exc:
                logger.error("Error in status change callback for %s: %s", self.source, exc)

    def start(self) -> None:
        """Start the stream processing worker thread."""
        with self._lock:
            if self._status.state in (TranscriptionState.RUNNING, TranscriptionState.INITIALIZING):
                logger.warning("StreamProcessor [%s] already active", self.source)
                return

            self._stop_event.clear()
            self._consumer_queue = self.buffer.create_consumer_queue(maxsize=self.config.queue_max_size)
            self._status.state = TranscriptionState.INITIALIZING
            self._status.error = None

        self._thread = threading.Thread(
            target=self._worker_loop,
            name=f"Callrizer-Transcribe-{self.source}",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop processing chunks and release resources."""
        with self._lock:
            if self._status.state == TranscriptionState.STOPPED:
                return
            self._stop_event.set()
            thread = self._thread
            q = self._consumer_queue

        if thread and thread.is_alive():
            thread.join(timeout=3.0)

        # Unregister queue from ring buffer
        if q:
            self.buffer.remove_consumer_queue(q)
            while True:
                try:
                    q.get_nowait()
                except queue.Empty:
                    break

        with self._publication_lock:
            self.segmenter.reset()

        with self._lock:
            self._thread = None
            self._consumer_queue = None
            if self._status.state != TranscriptionState.ERROR:
                self._status.state = TranscriptionState.STOPPED

        logger.info("StreamProcessor [%s] stopped successfully", self.source)
        if self.on_status_change:
            try:
                self.on_status_change(self.status)
            except Exception as exc:
                logger.error("Error in stop status callback for %s: %s", self.source, exc)

    def _worker_loop(self) -> None:
        """Worker loop consuming audio chunks, performing VAD, and invoking Whisper."""
        logger.info("StreamProcessor [%s] worker thread started", self.source)
        self._set_status(TranscriptionState.RUNNING)
        consumer_queue = self._consumer_queue

        while not self._stop_event.is_set():
            try:
                chunk = consumer_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            try:
                # Run VAD and segmentation
                with self._publication_lock:
                    if self._stop_event.is_set():
                        break
                    speech_segment = self.segmenter.process_chunk(chunk)
                if speech_segment:
                    self._transcribe_and_emit(speech_segment)
            except Exception as exc:
                logger.error("Processing error in [%s] audio chunk: %s", self.source, exc)
                if self.on_error:
                    self.on_error(self.source, str(exc))

    def _transcribe_and_emit(self, speech_segment) -> None:
        """Transcribe a finalized speech segment and emit the resulting text."""
        try:
            results = self.whisper_engine.transcribe_segment(
                speech_segment,
                language=self.config.language,
            )

            with self._publication_lock:
                if not self._stop_event.is_set():
                    self._emit_results(results, speech_segment)
        except Exception:
            logger.error("Speech inference failed for %s", self.source)
            if self.on_error and not self._stop_event.is_set():
                self.on_error(self.source, "Speech inference failed")

    def _emit_results(self, results, speech_segment) -> None:
        with self._lock:
            self._metrics.audio_seconds_processed += speech_segment.duration
        if not results:
            return

        # If speaker manager is available, attribute the speech segment
        spk_id = None
        spk_name = None
        spk_conf = None
        attr_status = "assigned"

        if self.speaker_manager:
            try:
                spk_id, spk_name, spk_conf, attr_status = self.speaker_manager.attribute_segment(speech_segment)
            except Exception as attr_exc:
                logger.error("Speaker attribution error for [%s]: %s", self.source, attr_exc)

        # Dispatch transcripts to consumer
        for segment in results:
            if spk_id is not None:
                segment.speaker_id = spk_id
                segment.speaker_display_name = spk_name
                segment.speaker_confidence = spk_conf
                segment.attribution_status = attr_status

            latency_ms = max(0.0, (time.monotonic() - segment.end_time) * 1000.0)
            with self._lock:
                self._metrics.segments_processed += 1
                self._metrics.last_latency_ms = round(latency_ms, 1)
                avg = self._metrics.avg_latency_ms
                self._metrics.avg_latency_ms = avg + (latency_ms - avg) / self._metrics.segments_processed
            if self.on_transcript:
                try:
                    self.on_transcript(segment)
                except Exception as exc:
                    logger.error("Error in transcript emission callback: %s", exc)



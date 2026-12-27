"""Unified transcription coordinator managing dual speech-to-text pipelines and WebSocket event bridging."""

import asyncio
import threading
import time
from typing import Dict, Optional

from app.audio.audio_manager import audio_manager
from app.core.logging import logger
from app.diarization.models import Speaker
from app.diarization.speaker_manager import SpeakerManager
from app.transcription.reply_monitor import ReplyMonitor
from app.transcription.parakeet_engine import PARAKEET_MODEL, ParakeetEngine
from app.services.connection_manager import manager
from app.transcription.models import (
    StreamTranscriptionStatus,
    TranscriptSegment,
    TranscriptionConfiguration,
    TranscriptionMetrics,
    TranscriptionMetricsResponse,
    TranscriptionSource,
    TranscriptionState,
    TranscriptionStatusResponse,
)
from app.transcription.stream_processor import StreamProcessor
from app.transcription.whisper_engine import WhisperEngine


class TranscriptionManager:
    """Coordinates independent speech transcription for microphone and system audio loopback."""

    def __init__(
        self,
        config: Optional[TranscriptionConfiguration] = None,
        speaker_manager: Optional[SpeakerManager] = None,
    ) -> None:
        self.config = config or TranscriptionConfiguration(model_size=PARAKEET_MODEL, language="en")
        self.parakeet_engine = ParakeetEngine(get_names=self._configured_names)
        self.whisper_engine = WhisperEngine(
            model_size="base" if self.config.model_size == PARAKEET_MODEL else self.config.model_size,
            device=self.config.device,
            compute_type=self.config.compute_type,
        )

        self.speaker_manager = speaker_manager or SpeakerManager(
            on_speaker_detected=self._on_speaker_detected,
            on_speaker_updated=self._on_speaker_updated,
        )

        self.mic_processor: Optional[StreamProcessor] = None
        self.sys_processor: Optional[StreamProcessor] = None
        self._reply_monitor: Optional[ReplyMonitor] = None

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = threading.RLock()
        self.session_lock = threading.RLock()
        self._last_metrics_broadcast = 0.0

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Register the FastAPI asyncio event loop for threadsafe WebSocket broadcasting."""
        self._loop = loop
        logger.info("Transcription manager bound to FastAPI asyncio event loop")

    @staticmethod
    def _configured_names() -> tuple[str, ...]:
        from app.intelligence.intelligence_manager import intelligence_manager

        profile = intelligence_manager.user_profile
        return (profile.preferred_name, *profile.aliases)

    def _broadcast_threadsafe(self, message: dict) -> None:
        """Schedule a message broadcast on the FastAPI asyncio event loop."""
        if self._loop and self._loop.is_running() and manager.connection_count > 0:
            try:
                asyncio.run_coroutine_threadsafe(manager.broadcast(message), self._loop)
            except Exception as exc:
                logger.debug("Failed to dispatch transcription broadcast: %s", exc)

    def _on_transcript(self, segment: TranscriptSegment, reply_monitor: Optional[ReplyMonitor] = None) -> None:
        """Handle newly produced finalized transcript segment."""
        self._broadcast_threadsafe({
            "type": "transcript_final",
            "payload": segment.model_dump(),
        })
        self._maybe_broadcast_metrics()

        # Feed finalized segment to conversation intelligence engine
        try:
            from app.intelligence.intelligence_manager import intelligence_manager
            intelligence_manager.process_segment(segment, reply_monitor=reply_monitor)
        except Exception as exc:
            logger.error("Error processing transcript in intelligence engine: %s", exc)

    def _on_speaker_detected(self, speaker: Speaker) -> None:
        """Handle newly discovered speaker in the conversation."""
        self._broadcast_threadsafe({
            "type": "speaker_detected",
            "payload": speaker.model_dump(),
        })

    def _on_speaker_updated(self, speaker: Speaker) -> None:
        """Handle updated speaker display name or metadata."""
        self._broadcast_threadsafe({
            "type": "speaker_updated",
            "payload": speaker.model_dump(),
        })

    def _on_status_change(self, status: StreamTranscriptionStatus) -> None:
        """Handle stream processor state change."""
        self._broadcast_threadsafe({
            "type": "transcription_status",
            "payload": self.get_status().model_dump(),
        })

    def _on_error(self, source: str, error: str) -> None:
        """Handle stream processor error."""
        self._broadcast_threadsafe({
            "type": "transcription_error",
            "payload": {
                "source": source,
                "error": error,
                "timestamp": time.time(),
            },
        })

    def _maybe_broadcast_metrics(self) -> None:
        """Periodically broadcast performance and queue telemetry."""
        now = time.monotonic()
        if (now - self._last_metrics_broadcast) >= 1.0:
            self._last_metrics_broadcast = now
            self._broadcast_threadsafe({
                "type": "transcription_metrics",
                "payload": self.get_metrics().model_dump(),
            })

    def start(
        self, config_override: Optional[TranscriptionConfiguration] = None, *,
        microphone_id: Optional[str] = None, speaker_id: Optional[str] = None,
        meet_owner: object | None = None,
    ) -> TranscriptionStatusResponse:
        """Start dual transcription pipelines for microphone and system audio.
        
        Requires that audio capture is active or initializing.
        """
        with self._lock:
            status = self.get_status()
            if status.active:
                logger.warning("Transcription is already active; ignoring duplicate start request")
                return status

            if config_override:
                self.config = config_override
            if self.config.model_size == PARAKEET_MODEL:
                engine = self.parakeet_engine
            else:
                if self.whisper_engine.model_size != self.config.model_size or self.whisper_engine.device != self.config.device:
                    self.whisper_engine.unload_model()
                    self.whisper_engine = WhisperEngine(
                        model_size=self.config.model_size,
                        device=self.config.device,
                        compute_type=self.config.compute_type,
                    )
                engine = self.whisper_engine

            # Resolve model failures before opening the microphone or loopback.
            if not engine.is_loaded:
                engine.load_model()

            # Check audio capture state
            audio_status = audio_manager.get_status()
            if meet_owner is not None and not audio_manager.owns_meet(meet_owner):
                raise RuntimeError('Meet tab session ended before transcription started')
            if meet_owner is None and not audio_status.active:
                logger.warning("Audio capture is not active; attempting to auto-start audio capture")
                audio_manager.start(microphone_id=microphone_id, speaker_id=speaker_id)

            logger.info("Starting dual transcription engine (model: %s)", self.config.model_size)

            from app.attention.attention_manager import attention_manager

            def reply_policy() -> tuple[float, bool]:
                preferences = attention_manager.preferences
                return preferences.reply_window_seconds, preferences.suppress_on_local_speech

            reply_monitor = ReplyMonitor(audio_manager.mic_buffer, policy=reply_policy)
            self._reply_monitor = reply_monitor
            # Initialize independent stream processors
            self.mic_processor = StreamProcessor(
                source=TranscriptionSource.MICROPHONE.value,
                buffer=audio_manager.mic_buffer,
                whisper_engine=engine,
                config=self.config,
                speaker_manager=self.speaker_manager,
                on_transcript=self._on_transcript,
                on_status_change=self._on_status_change,
                on_error=self._on_error,
            )
            self.sys_processor = StreamProcessor(
                source=TranscriptionSource.SYSTEM_AUDIO.value,
                buffer=audio_manager.sys_buffer,
                whisper_engine=engine,
                config=self.config,
                speaker_manager=self.speaker_manager,
                on_transcript=lambda segment: self._on_transcript(segment, reply_monitor),
                on_status_change=self._on_status_change,
                on_error=self._on_error,
            )
            if meet_owner is not None:
                self.mic_processor = None
            mic_to_start = self.mic_processor
            sys_to_start = self.sys_processor

        # Start worker threads outside manager lock to prevent callback deadlocks
        if mic_to_start:
            mic_to_start.start()
        if sys_to_start:
            sys_to_start.start()

        res_status = self.get_status()
        self._broadcast_threadsafe({
            "type": "transcription_status",
            "payload": res_status.model_dump(),
        })
        return res_status

    def stop(self) -> TranscriptionStatusResponse:
        """Stop transcription workers safely without stopping audio capture."""
        with self._lock:
            logger.info("Stopping dual transcription engines")
            mic_to_stop = self.mic_processor
            sys_to_stop = self.sys_processor
            self.mic_processor = None
            self.sys_processor = None
            if self._reply_monitor:
                self._reply_monitor.stop()
                self._reply_monitor = None

        # Stop worker threads outside manager lock
        if mic_to_stop:
            mic_to_stop.stop()
        if sys_to_stop:
            sys_to_stop.stop()

        res_status = self.get_status()
        self._broadcast_threadsafe({
            "type": "transcription_status",
            "payload": res_status.model_dump(),
        })
        return res_status

    def stop_and_clear(self) -> tuple[TranscriptionStatusResponse, object]:
        """End capture and discard all app-owned conversation state."""
        from app.attention.attention_manager import attention_manager
        from app.intelligence.intelligence_manager import intelligence_manager

        with self.session_lock:
            audio_status = audio_manager.stop()
            transcription_status = self.stop()
            intelligence_manager.reset()
            attention_manager.reset()
            self.speaker_manager.reset()
            self._broadcast_threadsafe({"type": "session_cleared", "payload": {}})
            return transcription_status, audio_status

    def get_status(self) -> TranscriptionStatusResponse:
        """Return unified operational status for dual transcription streams."""
        with self._lock:
            mic_st = (
                self.mic_processor.status
                if self.mic_processor
                else StreamTranscriptionStatus(
                    state=TranscriptionState.STOPPED,
                    source=TranscriptionSource.MICROPHONE.value,
                    model=self.config.model_size,
                    language=self.config.language,
                )
            )
            sys_st = (
                self.sys_processor.status
                if self.sys_processor
                else StreamTranscriptionStatus(
                    state=TranscriptionState.STOPPED,
                    source=TranscriptionSource.SYSTEM_AUDIO.value,
                    model=self.config.model_size,
                    language=self.config.language,
                )
            )

            is_active = (
                mic_st.state in (TranscriptionState.RUNNING, TranscriptionState.INITIALIZING)
                or sys_st.state in (TranscriptionState.RUNNING, TranscriptionState.INITIALIZING)
            )
            engine = self.parakeet_engine if self.config.model_size == PARAKEET_MODEL else self.whisper_engine

            return TranscriptionStatusResponse(
                active=is_active,
                microphone=mic_st,
                system_audio=sys_st,
                model_size=self.config.model_size,
                device=engine.device,
                compute_type=engine.compute_type,
            )

    def get_metrics(self) -> TranscriptionMetricsResponse:
        """Return real-time processing metrics for both pipelines."""
        with self._lock:
            mic_m = self.mic_processor.metrics if self.mic_processor else TranscriptionMetrics(source="microphone")
            sys_m = self.sys_processor.metrics if self.sys_processor else TranscriptionMetrics(source="system_audio")

            return TranscriptionMetricsResponse(
                microphone=mic_m,
                system_audio=sys_m,
                timestamp=time.time(),
            )


# Global transcription manager singleton
transcription_manager = TranscriptionManager()

"""Microphone capture engine for user voice input."""

from typing import Callable, Optional
import threading
import time

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer, compute_audio_levels, to_mono, resample_audio
from app.audio.devices import get_microphone_device
from app.audio.models import AudioLevelData, StreamState, StreamStatus
from app.audio.recorder import open_capture_recorder
from app.core.logging import logger


class MicrophoneCaptureEngine:
    """Manages continuous microphone recording on a background worker thread."""

    def __init__(
        self,
        buffer: AudioRingBuffer,
        on_level: Optional[Callable[[AudioLevelData], None]] = None,
        on_status_change: Optional[Callable[[StreamStatus], None]] = None,
        sample_rate: int = 16000,
    ) -> None:
        self.buffer = buffer
        self.on_level = on_level
        self.on_status_change = on_status_change
        self.sample_rate = sample_rate

        self._status = StreamStatus(state=StreamState.IDLE, sample_rate=sample_rate, channels=1)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

    @property
    def status(self) -> StreamStatus:
        """Current snapshot of stream status."""
        with self._lock:
            return self._status.model_copy()

    def _set_status(self, state: StreamState, error: Optional[str] = None) -> None:
        with self._lock:
            self._status.state = state
            self._status.error = error
            current_status = self._status.model_copy()

        logger.info("Microphone stream status changed to: %s (error: %s)", state, error)
        if self.on_status_change:
            try:
                self.on_status_change(current_status)
            except Exception as exc:
                logger.error("Error in microphone status callback: %s", exc)

    def start(self, device_id: Optional[str] = None) -> None:
        """Start microphone capture in a background thread."""
        with self._lock:
            if self._status.state in (StreamState.RUNNING, StreamState.STARTING):
                logger.warning("Microphone capture start requested while already active")
                return

            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError('Previous audio capture is still closing')
            self._stop_event.clear()
            self._status.state = StreamState.STARTING
            self._status.error = None
            self._status.device_id = device_id

        # Spawn worker thread
        self._thread = threading.Thread(
            target=self._capture_worker,
            args=(device_id,),
            name="Callrizer-MicCapture",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """Stop microphone capture safely."""
        with self._lock:
            if self._status.state in (StreamState.STOPPED, StreamState.IDLE):
                return
            self._stop_event.set()
            thread = self._thread

        if thread and thread.is_alive():
            thread.join(timeout=2.0)

        with self._lock:
            if thread is None or not thread.is_alive():
                self._thread = None
            if self._status.state != StreamState.ERROR:
                self._status.state = StreamState.STOPPED

        logger.info("Microphone capture stopped successfully")
        if self.on_status_change:
            try:
                self.on_status_change(self.status)
            except Exception as exc:
                logger.error("Error in microphone status callback on stop: %s", exc)

    def _capture_worker(self, device_id: Optional[str]) -> None:
        """Worker thread executing continuous recording."""
        mic = None
        try:
            mic = get_microphone_device(device_id)
            if not mic:
                raise RuntimeError(f"Microphone device '{device_id or 'default'}' could not be located.")

            with self._lock:
                self._status.device_id = str(mic.id)
                self._status.device_name = mic.name

            logger.info("Acquired microphone: %s (ID: %s)", mic.name, mic.id)
        except Exception as exc:
            err_msg = f"Failed to open microphone: {exc}"
            logger.error(err_msg)
            self._set_status(StreamState.ERROR, error=err_msg)
            return

        chunk_duration = 0.1  # 100 ms
        target_sr = self.sample_rate

        try:
            with open_capture_recorder(mic, target_sr) as rec:
                actual_sr = rec.samplerate
                self._set_status(StreamState.RUNNING)
                frames_per_chunk = int(round(actual_sr * chunk_duration))

                while not self._stop_event.is_set():
                    raw_data = rec.record(numframes=frames_per_chunk)
                    
                    # Convert to mono float32
                    mono_data = to_mono(raw_data)

                    if actual_sr != target_sr:
                        mono_data = resample_audio(mono_data, actual_sr, target_sr)

                    # Create chunk with independent monotonic timestamp
                    chunk = AudioChunk(
                        data=mono_data,
                        timestamp=time.monotonic() - len(mono_data) / target_sr,
                        wall_time=time.time() - len(mono_data) / target_sr,
                        sample_rate=target_sr,
                        channels=1,
                        duration=len(mono_data) / float(target_sr),
                        stream_type="microphone",
                    )
                    with self._lock:
                        if self._stop_event.is_set():
                            break
                        self.buffer.push(chunk)

                    # Compute levels and dispatch telemetry
                    levels = compute_audio_levels(mono_data)
                    if self.on_level:
                        try:
                            self.on_level(levels)
                        except Exception as exc:
                            logger.error("Error in mic audio level callback: %s", exc)

        except Exception as exc:
            if not self._stop_event.is_set():
                err_msg = f"Microphone capture error during streaming: {exc}"
                logger.error(err_msg)
                self._set_status(StreamState.ERROR, error=err_msg)
            else:
                logger.debug("Microphone capture loop terminated normally upon stop signal")


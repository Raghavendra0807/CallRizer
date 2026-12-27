"""Unified audio capture coordinator managing microphone and system audio streams."""

import asyncio
import secrets
import threading
import time
from typing import Optional

import numpy as np

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer, compute_audio_levels
from app.audio.microphone import MicrophoneCaptureEngine
from app.audio.models import (
    AudioLevelData,
    AudioStatusResponse,
    StreamState,
    StreamStatus,
)
from app.audio.system_audio import SystemAudioCaptureEngine
from app.core.logging import logger
from app.services.connection_manager import manager


class AudioManager:
    """Coordinates dual audio capture for both microphone and system audio.
    
    Provides thread-safe start, stop, state tracking, buffer management,
    and safe cross-thread event dispatching into the FastAPI asyncio loop.
    """

    def __init__(self, sample_rate: int = 16000) -> None:
        self.sample_rate = sample_rate
        self.mic_buffer = AudioRingBuffer(max_chunks=300, stream_type="microphone")
        self.sys_buffer = AudioRingBuffer(max_chunks=300, stream_type="system_audio")

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._lock = threading.Lock()
        self._meet_owner: object | None = None
        self._meet_code = ''
        self._meet_expires = 0.0

        # Telemetry state
        self._latest_mic_level = AudioLevelData()
        self._latest_sys_level = AudioLevelData()
        self._last_level_broadcast = 0.0
        self._level_throttle_interval = 0.08  # ~12 updates per second

        # Instantiate independent engines
        self.mic_engine = MicrophoneCaptureEngine(
            buffer=self.mic_buffer,
            on_level=self._on_mic_level,
            on_status_change=self._on_mic_status_change,
            sample_rate=self.sample_rate,
        )
        self.sys_engine = SystemAudioCaptureEngine(
            buffer=self.sys_buffer,
            on_level=self._on_sys_level,
            on_status_change=self._on_sys_status_change,
            sample_rate=self.sample_rate,
        )

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Register the running FastAPI asyncio event loop for threadsafe WebSocket broadcasts."""
        self._loop = loop
        logger.info("Audio manager bound to FastAPI asyncio event loop")

    def _broadcast_threadsafe(self, message: dict) -> None:
        """Schedule a WebSocket broadcast onto the asyncio event loop from any worker thread."""
        if self._loop and self._loop.is_running() and manager.connection_count > 0:
            try:
                asyncio.run_coroutine_threadsafe(manager.broadcast(message), self._loop)
            except Exception as exc:
                logger.debug("Failed to schedule threadsafe broadcast: %s", exc)

    def _on_mic_level(self, level: AudioLevelData) -> None:
        self._latest_mic_level = level
        self._maybe_broadcast_levels()

    def _on_sys_level(self, level: AudioLevelData) -> None:
        self._latest_sys_level = level
        self._maybe_broadcast_levels()

    def _maybe_broadcast_levels(self) -> None:
        now = time.monotonic()
        if (now - self._last_level_broadcast) >= self._level_throttle_interval:
            self._last_level_broadcast = now
            self._broadcast_threadsafe({
                "type": "audio_level",
                "payload": {
                    "microphone": self._latest_mic_level.model_dump(),
                    "system_audio": self._latest_sys_level.model_dump(),
                    "timestamp": time.time(),
                },
            })

    def _on_mic_status_change(self, status: StreamStatus) -> None:
        logger.info("Broadcasting microphone status change: %s", status.state)
        self._broadcast_threadsafe({
            "type": "audio_status",
            "payload": self.get_status().model_dump(),
        })
        if status.state == StreamState.ERROR and status.error:
            self._broadcast_threadsafe({
                "type": "audio_error",
                "payload": {
                    "stream": "microphone",
                    "error": status.error,
                    "timestamp": time.time(),
                },
            })

    def _on_sys_status_change(self, status: StreamStatus) -> None:
        logger.info("Broadcasting system audio status change: %s", status.state)
        self._broadcast_threadsafe({
            "type": "audio_status",
            "payload": self.get_status().model_dump(),
        })
        if status.state == StreamState.ERROR and status.error:
            self._broadcast_threadsafe({
                "type": "audio_error",
                "payload": {
                    "stream": "system_audio",
                    "error": status.error,
                    "timestamp": time.time(),
                },
            })

    def issue_meet_code(self) -> str:
        with self._lock:
            self._meet_code = secrets.token_urlsafe(24)
            self._meet_expires = time.monotonic() + 120
            return self._meet_code

    def claim_meet(self, code: str, owner: object) -> bool:
        with self._lock:
            if (
                self.get_status().active or len(code) != 32 or not code.isascii()
                or time.monotonic() >= self._meet_expires
                or not secrets.compare_digest(self._meet_code, code)
            ):
                return False
            self._meet_code = ''
            self._meet_owner = owner
        self._broadcast_threadsafe({"type": "audio_status", "payload": self.get_status().model_dump()})
        return True

    def owns_meet(self, owner: object) -> bool:
        return self._meet_owner is owner

    def push_meet(self, owner: object, frame: bytes) -> bool:
        with self._lock:
            if not self.owns_meet(owner):
                return False
            data = np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768
            self.sys_buffer.push(AudioChunk(
                data=data, timestamp=time.monotonic(), wall_time=time.time(),
                sample_rate=16000, channels=1, duration=0.1, stream_type="system_audio",
            ))
            self._on_sys_level(compute_audio_levels(data))
            return True

    def start(self, microphone_id: Optional[str] = None, speaker_id: Optional[str] = None) -> AudioStatusResponse:
        """Initiate simultaneous dual audio capture for both microphone and system audio.
        
        Safe against duplicate start invocations.
        """
        with self._lock:
            mic_status = self.mic_engine.status
            sys_status = self.sys_engine.status

            is_already_active = mic_status.state in (StreamState.RUNNING, StreamState.STARTING) or \
                                sys_status.state in (StreamState.RUNNING, StreamState.STARTING)

            if is_already_active or self._meet_owner is not None:
                logger.warning("Audio capture is already active; ignoring duplicate start request")
                return self.get_status()

            logger.info(
                "Starting dual audio capture session (mic: %s, speaker: %s, sr: %d)",
                microphone_id or "default",
                speaker_id or "default",
                self.sample_rate,
            )

            self._meet_code = ''
            # Start independent engines
            self.mic_engine.start(device_id=microphone_id)
            self.sys_engine.start(speaker_id=speaker_id)

        # Broadcast initial status change
        status = self.get_status()
        self._broadcast_threadsafe({
            "type": "audio_status",
            "payload": status.model_dump(),
        })
        return status

    def stop(self) -> AudioStatusResponse:
        """Stop both audio capture streams cleanly.
        
        Safe to invoke repeatedly even if capture is already stopped or idle.
        """
        with self._lock:
            logger.info("Stopping dual audio capture session")
            self._meet_code = ''
            self._meet_owner = None
            self.mic_engine.stop()
            self.sys_engine.stop()
            self.mic_buffer.clear()
            self.sys_buffer.clear()

            # Reset levels
            self._latest_mic_level = AudioLevelData()
            self._latest_sys_level = AudioLevelData()

        status = self.get_status()
        self._broadcast_threadsafe({
            "type": "audio_status",
            "payload": status.model_dump(),
        })
        # Reset meters on frontend
        self._broadcast_threadsafe({
            "type": "audio_level",
            "payload": {
                "microphone": self._latest_mic_level.model_dump(),
                "system_audio": self._latest_sys_level.model_dump(),
                "timestamp": time.time(),
            },
        })
        return status

    def get_status(self) -> AudioStatusResponse:
        """Retrieve unified status for both audio streams."""
        mic_status = self.mic_engine.status
        sys_status = self.sys_engine.status

        if self._meet_owner is not None:
            sys_status = StreamStatus(state=StreamState.RUNNING, device_name='Google Meet tab')

        is_active = (
            mic_status.state in (StreamState.RUNNING, StreamState.STARTING) or
            sys_status.state in (StreamState.RUNNING, StreamState.STARTING)
        )

        return AudioStatusResponse(
            active=is_active,
            microphone=mic_status,
            system_audio=sys_status,
        )


# Global audio manager singleton
audio_manager = AudioManager()


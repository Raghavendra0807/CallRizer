"""Track whether the local user starts speaking after a directed request."""

from collections import deque
import logging
import queue
import threading
import time
from typing import Callable

from app.audio.audio_buffer import AudioRingBuffer
from app.transcription.vad import SileroVAD

REPLY_WINDOW_SECONDS = 3.0
_POLL_SECONDS = 0.05
_CLOCK_TOLERANCE = 0.15
_SPEECH_GAP_SECONDS = 0.25
_HISTORY_SECONDS = 30.0
logger = logging.getLogger(__name__)


class ReplyMonitor:
    """Run microphone VAD independently of the speech-to-text queue."""

    def __init__(self, buffer: AudioRingBuffer, policy: Callable[[], tuple[float, bool]] | None = None) -> None:
        self._buffer = buffer
        self._vad = SileroVAD()
        self._chunks = buffer.create_consumer_queue()
        self._speech_starts: deque[float] = deque()
        self._last_speech_end = float("-inf")
        self._processed_until = float("-inf")
        self._policy = policy or (lambda: (REPLY_WINDOW_SECONDS, True))
        self._pending: list[tuple[float, float, bool, Callable[[], object]]] = []
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._worker = threading.Thread(target=self._run, name="CallRizer-ReplyMonitor", daemon=True)
        self._worker.start()

    def watch(self, request_end: float, notify: Callable[[], object]) -> None:
        seconds, suppress = self._policy()
        with self._lock:
            if not self._stopped.is_set():
                self._pending.append((request_end, request_end + seconds, suppress and seconds > 0, notify))

    def stop(self) -> None:
        with self._lock:
            self._stopped.set()
            self._pending.clear()
        self._buffer.remove_consumer_queue(self._chunks)
        self._worker.join(timeout=1)

    def _run(self) -> None:
        while not self._stopped.is_set():
            try:
                chunk = self._chunks.get(timeout=_POLL_SECONDS)
            except queue.Empty:
                pass
            else:
                speech, _, _ = self._vad.process_chunk(chunk.data)
                self._processed_until = chunk.timestamp + chunk.duration
                if speech:
                    if chunk.timestamp > self._last_speech_end + _SPEECH_GAP_SECONDS:
                        self._speech_starts.append(chunk.timestamp)
                    self._last_speech_end = self._processed_until

            self._resolve_due(time.monotonic())

    def _resolve_due(self, now: float) -> None:
        while self._speech_starts and self._speech_starts[0] < now - _HISTORY_SECONDS:
            self._speech_starts.popleft()

        with self._lock:
            waiting = []
            for request_end, deadline, suppress, notify in self._pending:
                if suppress and any(request_end <= onset <= deadline for onset in self._speech_starts):
                    continue
                # Allow the microphone block spanning the deadline to arrive.
                # A missing or stalled microphone must never hold an alert indefinitely.
                if now < deadline or (suppress and self._processed_until < deadline and now < deadline + _CLOCK_TOLERANCE):
                    waiting.append((request_end, deadline, suppress, notify))
                    continue
                try:
                    notify()
                except Exception:
                    logger.exception("Failed to publish unanswered-request alert")
            self._pending = waiting

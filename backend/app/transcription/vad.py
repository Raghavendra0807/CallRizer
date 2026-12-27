"""Silero Voice Activity Detection (VAD) wrapper for real-time speech boundary identification."""

import threading
from typing import Optional, Tuple
import numpy as np

from app.core.logging import logger

# Global singleton storage for the underlying ONNX Silero VAD model
_GLOBAL_VAD_MODEL = None
_GLOBAL_VAD_LOCK = threading.Lock()


def get_shared_vad_model():
    """Retrieve or lazily initialize the shared ONNX Silero VAD model."""
    global _GLOBAL_VAD_MODEL
    with _GLOBAL_VAD_LOCK:
        if _GLOBAL_VAD_MODEL is None:
            from faster_whisper.vad import get_vad_model
            logger.info("Initializing shared Silero VAD ONNX model")
            _GLOBAL_VAD_MODEL = get_vad_model()
    return _GLOBAL_VAD_MODEL


class SileroVAD:
    """Incremental, frame-aligned VAD detector for 16 kHz mono Float32 audio streams.
    
    Buffers residual samples to satisfy Silero's 512-sample (32 ms) window requirement.
    """

    WINDOW_SIZE_SAMPLES = 512  # 32 ms at 16000 Hz

    def __init__(self, threshold: float = 0.5) -> None:
        self.threshold = threshold
        self.model = get_shared_vad_model()
        self._residual = np.empty(0, dtype=np.float32)
        self._h = np.zeros((1, 1, 128), dtype=np.float32)
        self._c = np.zeros((1, 1, 128), dtype=np.float32)
        self._context = np.zeros((1, 64), dtype=np.float32)
        self._lock = threading.Lock()

    def process_chunk(self, audio_chunk: np.ndarray) -> Tuple[bool, float, float]:
        """Evaluate an incoming audio chunk for presence of human speech.
        
        Args:
            audio_chunk: 1D float32 array at 16 kHz.
            
        Returns:
            Tuple of:
              - is_speech (bool): True if speech detected above threshold.
              - max_prob (float): Maximum probability across analyzed 32ms frames.
              - avg_prob (float): Mean probability across analyzed 32ms frames.
        """
        if audio_chunk is None or len(audio_chunk) == 0:
            return False, 0.0, 0.0

        with self._lock:
            # Concatenate any leftover samples from previous call
            if len(self._residual) > 0:
                combined = np.concatenate([self._residual, audio_chunk])
            else:
                combined = audio_chunk

            num_samples = len(combined)
            frames_to_process = (num_samples // self.WINDOW_SIZE_SAMPLES) * self.WINDOW_SIZE_SAMPLES

            if frames_to_process == 0:
                # Not enough samples for a complete 512-sample frame; retain all
                self._residual = combined
                return False, 0.0, 0.0

            # Split processable audio and new residual
            processable = combined[:frames_to_process]
            self._residual = combined[frames_to_process:]

            # Run inference
            try:
                frames = processable.reshape(-1, self.WINDOW_SIZE_SAMPLES)
                contexts = np.concatenate([self._context, frames[:-1, -64:]], axis=0)
                inputs = np.concatenate([contexts, frames], axis=1)
                probs, self._h, self._c = self.model.session.run(
                    None, {"input": inputs, "h": self._h, "c": self._c}
                )
                self._context = frames[-1:, -64:].copy()
                if len(probs) == 0:
                    return False, 0.0, 0.0

                max_prob = float(np.max(probs))
                avg_prob = float(np.mean(probs))
                is_speech = max_prob >= self.threshold

                return is_speech, max_prob, avg_prob
            except Exception as exc:
                logger.error("VAD inference error: %s", exc)
                return False, 0.0, 0.0

    def reset(self) -> None:
        """Reset internal residual buffer and state."""
        with self._lock:
            self._residual = np.empty(0, dtype=np.float32)
            self._h.fill(0)
            self._c.fill(0)
            self._context.fill(0)


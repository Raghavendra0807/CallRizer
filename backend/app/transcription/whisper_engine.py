"""Faster-Whisper speech-to-text inference engine wrapper with device autodetection."""

import math
import os
import threading
import time
from typing import List, Optional, Tuple
import uuid
import ctranslate2
from faster_whisper import WhisperModel

from app.core.logging import logger
from app.diarization.alignment import format_word_tokens
from app.transcription.models import SegmentStatus, SpeechSegment, TranscriptSegment


def detect_optimal_device(requested_device: Optional[str] = None) -> Tuple[str, str]:
    """Determine the optimal computation device and compute type.
    
    Returns:
        (device, compute_type): e.g. ("cuda", "float16") or ("cpu", "int8")
    """
    if requested_device == "cuda":
        if ctranslate2.get_cuda_device_count() > 0:
            return "cuda", "float16"
        logger.warning("CUDA was requested but no CUDA device is available; falling back to CPU")
        return "cpu", "int8"

    if requested_device == "cpu":
        return "cpu", "int8"

    # Auto-detection
    if ctranslate2.get_cuda_device_count() > 0:
        logger.info("NVIDIA GPU detected (%d CUDA device(s)); selecting CUDA float16", ctranslate2.get_cuda_device_count())
        return "cuda", "float16"

    return "cpu", "int8"


class WhisperEngine:
    """Thread-safe, lazy-loaded speech-to-text inference engine using faster-whisper."""

    def __init__(
        self,
        model_size: str = "base",
        device: Optional[str] = None,
        compute_type: Optional[str] = None,
    ) -> None:
        self.model_size = model_size
        self._requested_device = device
        self._requested_compute_type = compute_type
        
        self.device, self.compute_type = self._resolve_device_and_type()
        self._model: Optional[WhisperModel] = None
        self._lock = threading.Lock()
        self._inference_lock = threading.Lock()

    def _resolve_device_and_type(self) -> Tuple[str, str]:
        dev, ctype = detect_optimal_device(self._requested_device)
        if self._requested_compute_type:
            ctype = self._requested_compute_type
        return dev, ctype

    @property
    def is_loaded(self) -> bool:
        """Check if the Whisper model is currently loaded in memory."""
        with self._lock:
            return self._model is not None

    def load_model(self) -> None:
        """Load the model into memory if not already initialized."""
        with self._lock:
            if self._model is not None:
                return

            logger.info(
                "Loading faster-whisper model '%s' (device: %s, compute: %s)",
                self.model_size,
                self.device,
                self.compute_type,
            )

            from pathlib import Path
            import sys
            from app.core.config import settings

            # Check local models directory first
            model_target = self.model_size
            candidate_paths = [
                settings.MODELS_DIR / "whisper" / self.model_size,
                settings.MODELS_DIR / self.model_size,
            ]
            if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                candidate_paths.append(Path(sys._MEIPASS) / "models" / "whisper" / self.model_size)

            for p in candidate_paths:
                try:
                    if p.exists() and (p / "model.bin").exists():
                        model_target = str(p)
                        logger.info("Found local faster-whisper model at %s", model_target)
                        break
                except Exception:
                    pass

            if model_target == self.model_size:
                try:
                    import faster_whisper
                    cached = faster_whisper.download_model(self.model_size, local_files_only=True)
                    if cached and os.path.exists(cached):
                        model_target = str(cached)
                        logger.info("Found cached faster-whisper model at %s", model_target)
                except Exception:
                    pass

            download_root = str(settings.MODELS_DIR / "whisper") if (settings.MODELS_DIR and model_target == self.model_size) else None

            try:
                self._model = WhisperModel(
                    model_target,
                    device=self.device,
                    compute_type=self.compute_type,
                    download_root=download_root,
                )
                logger.info("Successfully loaded faster-whisper model '%s'", self.model_size)
            except Exception as exc:
                if self.device == "cuda":
                    logger.warning("Failed to initialize model on CUDA (%s); falling back to CPU int8", exc)
                    self.device = "cpu"
                    self.compute_type = "int8"
                    self._model = WhisperModel(
                        model_target,
                        device=self.device,
                        compute_type=self.compute_type,
                        download_root=download_root,
                    )
                    logger.info("Successfully loaded fallback CPU faster-whisper model '%s'", self.model_size)
                else:
                    logger.error("Failed to load faster-whisper model: %s", exc)
                    raise RuntimeError(f"Whisper model loading failed: {exc}") from exc

    def unload_model(self) -> None:
        """Release the loaded model to free system RAM/VRAM."""
        with self._lock:
            if self._model is not None:
                del self._model
                self._model = None
                logger.info("Unloaded faster-whisper model '%s'", self.model_size)

    def transcribe_segment(
        self,
        segment: SpeechSegment,
        language: Optional[str] = None,
    ) -> List[TranscriptSegment]:
        """Perform speech-to-text inference on a SpeechSegment.
        
        Preserves segment timestamps and produces structured TranscriptSegment models.
        """
        if not self.is_loaded:
            self.load_model()

        if segment.audio is None or len(segment.audio) == 0:
            return []

        # Acquire inference lock to serialize access between worker threads cleanly
        with self._inference_lock:
            start_infer = time.monotonic()
            try:
                whisper_segments, info = self._model.transcribe(
                    segment.audio,
                    beam_size=1,            # Greedy decoding for minimal real-time latency
                    best_of=1,
                    temperature=0.0,
                    language=language,
                    task="transcribe",
                    vad_filter=False,       # VAD already handled by SileroVAD upstream
                    condition_on_previous_text=False,
                    word_timestamps=True,
                )

                results: List[TranscriptSegment] = []
                detected_lang = getattr(info, "language", language)

                for w_seg in whisper_segments:
                    text = w_seg.text.strip()
                    if not text:
                        continue

                    # Calculate confidence from avg_logprob if available
                    confidence = None
                    if hasattr(w_seg, "avg_logprob") and w_seg.avg_logprob is not None:
                        try:
                            confidence = round(math.exp(w_seg.avg_logprob), 3)
                        except (OverflowError, ValueError):
                            confidence = None

                    # Extract word-level timestamps
                    words = format_word_tokens(getattr(w_seg, "words", None), offset_time=segment.start_time)

                    # Calculate precise monotonic timestamps
                    seg_start = segment.start_time + w_seg.start
                    seg_end = segment.start_time + w_seg.end

                    transcript = TranscriptSegment(
                        id=str(uuid.uuid4()),
                        text=text,
                        source=segment.source,
                        start_time=round(seg_start, 3),
                        end_time=round(seg_end, 3),
                        created_at=round(time.time(), 3),
                        duration=round(w_seg.end - w_seg.start, 3),
                        language=detected_lang,
                        confidence=confidence,
                        status=SegmentStatus.FINAL,
                        speaker_id=None,
                        words=words if words else None,
                    )
                    results.append(transcript)

                elapsed = (time.monotonic() - start_infer) * 1000.0
                logger.debug(
                    "Transcribed %s segment in %.1f ms (%d segment(s) recognized)",
                    segment.source,
                    elapsed,
                    len(results),
                )
                return results

            except Exception as exc:
                logger.error("Whisper inference error on %s segment: %s", segment.source, exc)
                raise


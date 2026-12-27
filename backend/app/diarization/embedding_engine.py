"""Speaker embedding extraction engine using CAM++ ONNX model and 80-mel filterbanks."""

import logging
import os
import threading
import time
from typing import Optional

import numpy as np
import onnxruntime as ort

logger = logging.getLogger(__name__)

# Default model repository and filename on Hugging Face Hub
DEFAULT_REPO_ID = "csukuangfj/speaker-embedding-models"
DEFAULT_MODEL_FILENAME = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"


def compute_fbank(
    waveform: np.ndarray,
    sample_rate: int = 16000,
    n_mels: int = 80,
    n_fft: int = 512,
    hop_length: int = 160,
    win_length: int = 400,
) -> Optional[np.ndarray]:
    """Compute 80-bin log Mel-filterbank features with cepstral mean subtraction.
    
    Matches standard Kaldi / CAM++ audio preprocessing:
    - 25 ms frame length (400 samples at 16 kHz)
    - 10 ms frame shift (160 samples at 16 kHz)
    - Pre-emphasis coefficient 0.97
    - Hamming window
    - 80 Mel bins across 0 Hz to 8000 Hz
    - Mean-normalized across time
    """
    if len(waveform) < win_length:
        return None

    # Pre-emphasis
    signal = np.append(waveform[0], waveform[1:] - 0.97 * waveform[:-1])

    # Framing
    num_frames = 1 + int(np.floor((len(signal) - win_length) / hop_length))
    if num_frames <= 0:
        return None

    indices = (
        np.tile(np.arange(0, win_length), (num_frames, 1))
        + np.tile(np.arange(0, num_frames * hop_length, hop_length), (win_length, 1)).T
    )
    frames = signal[indices] * np.hamming(win_length)

    # FFT and Power Spectrum
    mag_frames = np.absolute(np.fft.rfft(frames, n_fft))
    pow_frames = (1.0 / n_fft) * (mag_frames ** 2)

    # Mel filterbank weights
    low_freq_mel = 0.0
    high_freq_mel = 2595.0 * np.log10(1.0 + (sample_rate / 2.0) / 700.0)
    mel_points = np.linspace(low_freq_mel, high_freq_mel, n_mels + 2)
    hz_points = 700.0 * (10.0 ** (mel_points / 2595.0) - 1.0)
    bin_points = np.floor((n_fft + 1) * hz_points / sample_rate).astype(int)

    fbank = np.zeros((n_mels, int(np.floor(n_fft / 2 + 1))))
    for m in range(1, n_mels + 1):
        f_m_minus = bin_points[m - 1]
        f_m = bin_points[m]
        f_m_plus = bin_points[m + 1]

        if f_m > f_m_minus:
            for k in range(f_m_minus, f_m):
                fbank[m - 1, k] = (k - bin_points[m - 1]) / (bin_points[m] - bin_points[m - 1])
        if f_m_plus > f_m:
            for k in range(f_m, f_m_plus):
                fbank[m - 1, k] = (bin_points[m + 1] - k) / (bin_points[m + 1] - bin_points[m])

    filter_banks = np.dot(pow_frames, fbank.T)
    filter_banks = np.where(filter_banks <= 0, np.finfo(float).eps, filter_banks)
    log_fbank = np.log(filter_banks)

    # Per-bin mean subtraction (CMN)
    log_fbank -= np.mean(log_fbank, axis=0, keepdims=True)

    return log_fbank.astype(np.float32)


class SpeakerEmbeddingEngine:
    """Extracts 512-dimensional speaker embeddings using the CAM++ ONNX model."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        min_duration: float = 0.4,
    ) -> None:
        self.min_duration = min_duration
        self._lock = threading.Lock()
        self._session: Optional[ort.InferenceSession] = None
        self._input_name: str = "x"
        self._output_name: str = "embedding"
        
        # Telemetry
        self._inference_count = 0
        self._total_inference_time_ms = 0.0
        self._last_inference_time_ms = 0.0

        resolved_model_path = model_path or self._resolve_model_path()
        if resolved_model_path and os.path.exists(resolved_model_path):
            self._load_session(resolved_model_path)
        else:
            logger.warning(
                "CAM++ speaker embedding model not found at %s. Speaker diarization will run in fallback mode.",
                resolved_model_path,
            )

    @staticmethod
    def _resolve_model_path() -> Optional[str]:
        """Resolve cached model path locally without requiring internet access."""
        from pathlib import Path
        import sys
        from app.core.config import settings

        # 1. Check settings.MODELS_DIR
        candidate_paths = [
            settings.MODELS_DIR / "diarization" / DEFAULT_MODEL_FILENAME,
            settings.MODELS_DIR / "diarization" / "campp_voxceleb.onnx",
            settings.MODELS_DIR / DEFAULT_MODEL_FILENAME,
            settings.MODELS_DIR / "campp_voxceleb.onnx",
        ]

        # 2. Check bundled resources if packaged with PyInstaller
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            meipass = Path(sys._MEIPASS)
            candidate_paths.extend([
                meipass / "models" / "diarization" / DEFAULT_MODEL_FILENAME,
                meipass / "models" / DEFAULT_MODEL_FILENAME,
                meipass / "models" / "campp_voxceleb.onnx",
            ])

        for p in candidate_paths:
            try:
                if p.exists() and p.is_file():
                    return str(p)
            except Exception:
                pass

        # 3. Check Hugging Face hub cache (local files only)
        try:
            from huggingface_hub import hf_hub_download
            try:
                # Try local cache first
                return hf_hub_download(
                    repo_id=DEFAULT_REPO_ID,
                    filename=DEFAULT_MODEL_FILENAME,
                    local_files_only=True,
                )
            except Exception:
                # Fallback to standard hub download if permitted in dev mode
                if not getattr(sys, "frozen", False):
                    return hf_hub_download(
                        repo_id=DEFAULT_REPO_ID,
                        filename=DEFAULT_MODEL_FILENAME,
                    )
        except Exception as e:
            logger.error("Failed to resolve speaker embedding model: %s", e)
            return None

    def _load_session(self, path: str) -> None:
        """Initialize ONNX Runtime inference session with CPU provider."""
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 2
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._session = ort.InferenceSession(
            path,
            sess_options=opts,
            providers=["CPUExecutionProvider"],
        )
        self._input_name = self._session.get_inputs()[0].name
        self._output_name = self._session.get_outputs()[0].name
        logger.info("Loaded CAM++ speaker embedding model from %s", path)

    @property
    def is_available(self) -> bool:
        """Whether the ONNX model is loaded and ready for inference."""
        return self._session is not None

    @property
    def metrics(self) -> dict:
        """Inference latency and throughput metrics."""
        with self._lock:
            avg_ms = (
                self._total_inference_time_ms / self._inference_count
                if self._inference_count > 0
                else 0.0
            )
            return {
                "inference_count": self._inference_count,
                "avg_inference_ms": round(avg_ms, 2),
                "last_inference_ms": round(self._last_inference_time_ms, 2),
            }

    def extract_embedding(
        self,
        audio: np.ndarray,
        sample_rate: int = 16000,
    ) -> Optional[np.ndarray]:
        """Extract a 512-dimensional L2-normalized speaker embedding.
        
        Args:
            audio: 1D float32 audio samples in range [-1.0, 1.0].
            sample_rate: Sample rate (must be 16000 for CAM++).
            
        Returns:
            Normalized 1D float32 embedding of length 512, or None if audio is
            too short, silent, or model is unavailable.
        """
        if self._session is None or len(audio) == 0:
            return None

        duration = len(audio) / float(sample_rate)
        if duration < self.min_duration:
            logger.debug("Utterance duration %.2fs is below minimum %.2fs", duration, self.min_duration)
            return None

        # Check for zero/near-zero energy
        energy = np.mean(np.square(audio))
        if energy < 1e-7:
            logger.debug("Audio energy %.2e is below noise floor", energy)
            return None

        # Feature extraction
        fbank = compute_fbank(audio, sample_rate=sample_rate)
        if fbank is None or len(fbank) < 10:
            return None

        # Add batch dimension: (1, num_frames, 80)
        input_tensor = np.expand_dims(fbank, axis=0)

        t_start = time.perf_counter()
        with self._lock:
            outputs = self._session.run(
                [self._output_name],
                {self._input_name: input_tensor},
            )
        elapsed_ms = (time.perf_counter() - t_start) * 1000.0

        raw_emb = outputs[0].flatten()
        norm = np.linalg.norm(raw_emb)
        if norm < 1e-10:
            return None

        norm_emb = (raw_emb / norm).astype(np.float32)

        with self._lock:
            self._inference_count += 1
            self._total_inference_time_ms += elapsed_ms
            self._last_inference_time_ms = elapsed_ms

        return norm_emb


"""Model management service for Callrizer AI models: Silero VAD, faster-whisper, and CAM++ ONNX.

Provides:
- Accurate model inventory and taxonomy (not_downloaded, download_incomplete, downloaded, loading, ready, failed).
- Safe, chunked, temporary-staged downloads with real-time progress tracking.
- Disk space availability checks and safety margins.
- Model integrity verification before atomic movement to final destinations.
- Safe initialization, memory verification, and fault-tolerant fallback.
"""

import asyncio
from enum import Enum
import hashlib
import json
import logging
import os
import platform
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Dict, List, Optional
import urllib.request
import urllib.error
import uuid

import numpy as np
from pydantic import BaseModel

from app.core.config import settings
from app.services.connection_manager import manager as ws_manager
from app.transcription.parakeet_engine import (
    PARAKEET_BYTES, PARAKEET_FILES, PARAKEET_URL, parakeet_files_ready, parakeet_model_dir,
)

logger = logging.getLogger(__name__)

# Model constants & Hugging Face Hub targets
CAM_REPO_ID = "csukuangfj/speaker-embedding-models"
CAM_FILENAME = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
CAM_RESOLVE_URL = (
    f"https://huggingface.co/{CAM_REPO_ID}/resolve/main/{CAM_FILENAME}"
)
CAM_APPROX_BYTES = 29_596_978  # Exact file size: ~28.2 MB

WHISPER_REPO_BASE = "https://huggingface.co/Systran/faster-whisper-"
WHISPER_FILES = [
    ("config.json", 2_309),
    ("tokenizer.json", 2_203_537),
    ("vocabulary.txt", 460_434),
    ("model.bin", 145_216_661),
]
WHISPER_APPROX_BYTES = 147_882_941  # Total: ~141 MB

SILERO_APPROX_BYTES = 1_245_151  # Exact file size: ~1.25 MB


class ModelStatus(str, Enum):
    """Lifecycle and operational readiness states for AI models."""

    NOT_DOWNLOADED = "not_downloaded"
    DOWNLOAD_INCOMPLETE = "download_incomplete"
    DOWNLOADED = "downloaded"
    LOADING = "loading"
    READY = "ready"
    FAILED = "failed"


class ModelAssetInfo(BaseModel):
    """Detailed metadata and operational state for an individual AI model asset."""

    name: str
    category: str  # "vad", "transcription", "diarization"
    purpose: str
    required: bool
    status: str
    file_present: bool
    loaded_in_memory: bool
    path: Optional[str] = None
    size_bytes: Optional[int] = None
    approx_required_bytes: int
    error: Optional[str] = None


class DownloadProgressInfo(BaseModel):
    """Real-time progress and telemetry for active model download jobs."""

    active: bool = False
    model_category: Optional[str] = None
    status: str = "idle"  # "idle", "downloading", "verifying", "completed", "failed"
    progress_percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int = 0
    speed_bytes_sec: float = 0.0
    error: Optional[str] = None


class SystemModelsResponse(BaseModel):
    """Complete system model inventory, storage telemetry, and operational readiness."""

    models_dir: str
    total_disk_space_bytes: int
    free_disk_space_bytes: int
    all_ready: bool
    required_ready: bool
    download_job: DownloadProgressInfo
    models: List[ModelAssetInfo]


def _get_path_size(path: Path) -> int:
    """Calculate the total size in bytes of a file or directory tree."""
    try:
        if not path.exists():
            return 0
        if path.is_file():
            return path.stat().st_size
        return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())
    except Exception:
        return 0


class ModelService:
    """Comprehensive service to inspect, download, verify, and initialize desktop AI models."""

    def __init__(self) -> None:
        self.settings = settings
        self._download_lock = threading.RLock()
        self._download_job = DownloadProgressInfo()
        self._model_errors: Dict[str, str] = {}
        self._model_loading: Dict[str, bool] = {}
        self._event_loop: Optional[asyncio.AbstractEventLoop] = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind active asyncio event loop for thread-safe WebSocket broadcasts."""
        self._event_loop = loop

    def _broadcast_event(self, event_type: str, payload: dict) -> None:
        """Thread-safe WebSocket event dispatch to all connected clients."""
        if self._event_loop and self._event_loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(
                    ws_manager.broadcast({"type": event_type, "payload": payload}),
                    self._event_loop,
                )
            except Exception as e:
                logger.debug("WebSocket broadcast error: %s", e)

    @property
    def download_job(self) -> DownloadProgressInfo:
        with self._download_lock:
            return self._download_job.model_copy()

    def _set_download_job(self, **kwargs) -> None:
        with self._download_lock:
            data = self._download_job.model_dump()
            data.update(kwargs)
            self._download_job = DownloadProgressInfo(**data)
            job_copy = self._download_job.model_dump()
        self._broadcast_event("model_download_progress", job_copy)

    def _check_disk_space(self, required_bytes: int) -> tuple[bool, int, int]:
        """Check if target storage drive has sufficient free space with safety buffer."""
        models_dir_path = self.settings.MODELS_DIR
        storage_check_path = models_dir_path if models_dir_path.exists() else Path.home()
        try:
            total, _, free = shutil.disk_usage(str(storage_check_path))
        except Exception:
            total, free = 0, 0

        # Require required_bytes + 50 MB safety margin
        safety_margin = 50 * 1024 * 1024
        has_space = free >= (required_bytes + safety_margin)
        return has_space, total, free

    # -------------------------------------------------------------------------
    # 1. Model Inspection
    # -------------------------------------------------------------------------

    def _inspect_vad(self) -> ModelAssetInfo:
        """Inspect Silero VAD model readiness and installation."""
        from app.transcription import vad as vad_module
        import faster_whisper.vad

        is_loaded = vad_module._GLOBAL_VAD_MODEL is not None
        resolved_path: Optional[str] = None
        file_present = False
        is_incomplete = False
        error_msg = self._model_errors.get("vad")

        # 1. Check local models directory
        local_vad = self.settings.MODELS_DIR / "vad" / "silero_vad_v6.onnx"
        local_tmp = self.settings.MODELS_DIR / "vad" / "silero_vad_v6.onnx.tmp"
        if local_tmp.exists():
            is_incomplete = True

        if local_vad.exists() and local_vad.is_file() and local_vad.stat().st_size > 500_000:
            resolved_path = str(local_vad)
            file_present = True

        # 2. Check bundled resources / site-packages
        if not file_present:
            try:
                assets_path = Path(faster_whisper.vad.get_assets_path()) / "silero_vad_v6.onnx"
                if assets_path.exists() and assets_path.stat().st_size > 500_000:
                    resolved_path = str(assets_path)
                    file_present = True
            except Exception:
                pass

        # 3. Check PyInstaller _MEIPASS if frozen
        if not file_present and getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            try:
                bundled_path = Path(sys._MEIPASS) / "_internal" / "faster_whisper" / "assets" / "silero_vad_v6.onnx"
                if bundled_path.exists():
                    resolved_path = str(bundled_path)
                    file_present = True
            except Exception:
                pass

        size_bytes = _get_path_size(Path(resolved_path)) if resolved_path else None

        # Determine status
        if self._model_loading.get("vad"):
            status = ModelStatus.LOADING.value
        elif error_msg:
            status = ModelStatus.FAILED.value
        elif is_incomplete:
            status = ModelStatus.DOWNLOAD_INCOMPLETE.value
        elif is_loaded:
            status = ModelStatus.READY.value
        elif file_present:
            status = ModelStatus.DOWNLOADED.value
        else:
            status = ModelStatus.NOT_DOWNLOADED.value

        return ModelAssetInfo(
            name="Silero VAD v6",
            category="vad",
            purpose="Voice Activity Detection & speech boundary segmentation (512-sample frames)",
            required=True,
            status=status,
            file_present=file_present,
            loaded_in_memory=is_loaded,
            path=resolved_path,
            size_bytes=size_bytes,
            approx_required_bytes=SILERO_APPROX_BYTES,
            error=error_msg,
        )

    def _inspect_whisper(self) -> ModelAssetInfo:
        """Inspect faster-whisper transcription model readiness and installation."""
        from app.transcription.transcription_manager import transcription_manager

        size_name = self.settings.WHISPER_MODEL_SIZE
        is_loaded = transcription_manager.whisper_engine.is_loaded
        resolved_path: Optional[str] = None
        file_present = False
        is_incomplete = False
        error_msg = self._model_errors.get("transcription")

        # 1. Check local models dir
        local_dir = self.settings.MODELS_DIR / "whisper" / size_name
        if local_dir.exists():
            model_bin = local_dir / "model.bin"
            cfg = local_dir / "config.json"
            if model_bin.exists() and model_bin.stat().st_size > 50_000_000 and cfg.exists():
                resolved_path = str(local_dir)
                file_present = True
            else:
                is_incomplete = True

        # Check for staging/temporary downloads
        whisper_parent = self.settings.MODELS_DIR / "whisper"
        if whisper_parent.exists():
            for p in whisper_parent.glob(f"{size_name}_staging_*"):
                is_incomplete = True

        # 2. Check bundled resources if packaged
        if not file_present:
            try:
                if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
                    bundled_dir = Path(sys._MEIPASS) / "models" / "whisper" / size_name
                    if bundled_dir.exists() and (bundled_dir / "model.bin").exists():
                        resolved_path = str(bundled_dir)
                        file_present = True
            except Exception:
                pass

        # 3. Check Hugging Face hub cache
        if not file_present:
            try:
                import faster_whisper
                cached_path = faster_whisper.download_model(size_name, local_files_only=True)
                if cached_path and os.path.exists(cached_path):
                    p = Path(cached_path)
                    if (p / "model.bin").exists() and (p / "config.json").exists():
                        resolved_path = str(cached_path)
                        file_present = True
            except Exception:
                pass

        size_bytes = _get_path_size(Path(resolved_path)) if resolved_path else None

        # Determine status
        if self._model_loading.get("transcription"):
            status = ModelStatus.LOADING.value
        elif error_msg:
            status = ModelStatus.FAILED.value
        elif is_incomplete:
            status = ModelStatus.DOWNLOAD_INCOMPLETE.value
        elif is_loaded:
            status = ModelStatus.READY.value
        elif file_present:
            status = ModelStatus.DOWNLOADED.value
        else:
            status = ModelStatus.NOT_DOWNLOADED.value

        approx_size = WHISPER_APPROX_BYTES if size_name == "base" else 75 * 1024 * 1024

        return ModelAssetInfo(
            name=f"faster-whisper ({size_name})",
            category="transcription",
            purpose="Local speech-to-text inference with word-level timestamps & punctuation",
            required=True,
            status=status,
            file_present=file_present,
            loaded_in_memory=is_loaded,
            path=resolved_path,
            size_bytes=size_bytes,
            approx_required_bytes=approx_size,
            error=error_msg,
        )

    def _inspect_diarization(self) -> ModelAssetInfo:
        """Inspect CAM++ speaker embedding ONNX model readiness and installation."""
        from app.diarization.embedding_engine import SpeakerEmbeddingEngine
        from app.transcription.transcription_manager import transcription_manager

        is_loaded = False
        try:
            embedder = transcription_manager.speaker_manager._embedding_engine
            is_loaded = embedder.is_available
        except Exception:
            is_loaded = False

        resolved_path: Optional[str] = None
        file_present = False
        is_incomplete = False
        error_msg = self._model_errors.get("diarization")

        # 1. Check local models dir
        local_cam = self.settings.MODELS_DIR / "diarization" / CAM_FILENAME
        local_tmp = self.settings.MODELS_DIR / "diarization" / f"{CAM_FILENAME}.tmp"
        if local_tmp.exists():
            is_incomplete = True

        if local_cam.exists() and local_cam.is_file() and local_cam.stat().st_size > 20_000_000:
            resolved_path = str(local_cam)
            file_present = True

        # 2. Check candidate resolution from SpeakerEmbeddingEngine
        if not file_present:
            try:
                candidate = SpeakerEmbeddingEngine._resolve_model_path()
                if candidate and os.path.isfile(candidate) and os.path.getsize(candidate) > 20_000_000:
                    resolved_path = candidate
                    file_present = True
            except Exception:
                pass

        size_bytes = _get_path_size(Path(resolved_path)) if resolved_path else None

        # Determine status
        if self._model_loading.get("diarization"):
            status = ModelStatus.LOADING.value
        elif error_msg:
            status = ModelStatus.FAILED.value
        elif is_incomplete:
            status = ModelStatus.DOWNLOAD_INCOMPLETE.value
        elif is_loaded:
            status = ModelStatus.READY.value
        elif file_present:
            status = ModelStatus.DOWNLOADED.value
        else:
            status = ModelStatus.NOT_DOWNLOADED.value

        return ModelAssetInfo(
            name="CAM++ VoxCeleb (16k)",
            category="diarization",
            purpose="Speaker voice embedding extraction & online cosine clustering for speaker attribution",
            required=False,
            status=status,
            file_present=file_present,
            loaded_in_memory=is_loaded,
            path=resolved_path,
            size_bytes=size_bytes,
            approx_required_bytes=CAM_APPROX_BYTES,
            error=error_msg,
        )

    def _inspect_parakeet(self) -> ModelAssetInfo:
        from app.transcription.transcription_manager import transcription_manager

        directory = parakeet_model_dir()
        present = parakeet_files_ready(directory)
        loaded = transcription_manager.parakeet_engine.is_loaded
        error = self._model_errors.get("parakeet")
        if self._model_loading.get("parakeet"):
            status = ModelStatus.LOADING
        elif error:
            status = ModelStatus.FAILED
        elif loaded:
            status = ModelStatus.READY
        elif present:
            status = ModelStatus.DOWNLOADED
        elif directory.exists() and any(directory.iterdir()):
            status = ModelStatus.DOWNLOAD_INCOMPLETE
        else:
            status = ModelStatus.NOT_DOWNLOADED
        return ModelAssetInfo(
            name="NVIDIA Parakeet TDT v2 (English, INT8)", category="parakeet",
            purpose="Local English speech-to-text for meeting alerts", required=True,
            status=status.value, file_present=present, loaded_in_memory=loaded,
            path=str(directory) if present else None, size_bytes=PARAKEET_BYTES if present else None,
            approx_required_bytes=PARAKEET_BYTES, error=error,
        )

    def get_status(self) -> SystemModelsResponse:
        """Inspect all AI model assets and return structured inventory, disk stats, and readiness."""
        vad_info = self._inspect_vad()
        diarization_info = self._inspect_diarization()

        models = [vad_info, self._inspect_parakeet(), diarization_info]
        if not self.settings.is_production:
            models.append(self._inspect_whisper())

        # Calculate disk storage
        models_dir_path = self.settings.MODELS_DIR
        storage_check_path = models_dir_path if models_dir_path.exists() else Path.home()
        try:
            total, _, free = shutil.disk_usage(str(storage_check_path))
        except Exception:
            total, free = 0, 0

        # Ready status checks
        all_ready = all(m.status == ModelStatus.READY.value for m in models)
        required_ready = all(
            m.status == ModelStatus.READY.value for m in models if m.required
        )

        return SystemModelsResponse(
            models_dir=str(models_dir_path),
            total_disk_space_bytes=total,
            free_disk_space_bytes=free,
            all_ready=all_ready,
            required_ready=required_ready,
            download_job=self.download_job,
            models=models,
        )

    # -------------------------------------------------------------------------
    # 2. Reliable Model Download Handling
    # -------------------------------------------------------------------------

    def download_model(self, model_category: Optional[str] = None) -> SystemModelsResponse:
        """Initiate safe, reliable, background model download with staging and progress tracking."""
        with self._download_lock:
            if self._download_job.active:
                logger.info("Download already in progress: %s", self._download_job.model_category)
                return self.get_status()

            # Clear previous errors for requested category
            if model_category:
                self._model_errors.pop(model_category, None)
            else:
                self._model_errors.clear()

            self._download_job = DownloadProgressInfo(
                active=True,
                model_category=model_category or "all",
                status="downloading",
                progress_percent=0.0,
                downloaded_bytes=0,
                total_bytes=0,
                speed_bytes_sec=0.0,
                error=None,
            )

        # Launch background worker
        thread = threading.Thread(
            target=self._download_worker,
            args=(model_category,),
            daemon=True,
            name="ModelDownloadWorker",
        )
        thread.start()

        return self.get_status()

    def _download_worker(self, model_category: Optional[str]) -> None:
        """Worker thread executing safe chunked downloads and staging."""
        self.settings.ensure_directories()
        start_time = time.time()

        categories_to_download: List[str] = []
        if model_category in (None, "all"):
            # Determine which models need downloading
            status = self.get_status()
            for m in status.models:
                if m.status in (
                    ModelStatus.NOT_DOWNLOADED.value,
                    ModelStatus.DOWNLOAD_INCOMPLETE.value,
                    ModelStatus.FAILED.value,
                ):
                    categories_to_download.append(m.category)
        else:
            categories_to_download = [model_category]

        if not categories_to_download:
            logger.info("All requested models are already downloaded.")
            self._set_download_job(active=False, status="completed", progress_percent=100.0)
            return

        # Calculate total bytes
        total_expected_bytes = 0
        if "vad" in categories_to_download:
            total_expected_bytes += SILERO_APPROX_BYTES
        if "transcription" in categories_to_download:
            total_expected_bytes += WHISPER_APPROX_BYTES
        if "diarization" in categories_to_download:
            total_expected_bytes += CAM_APPROX_BYTES
        if "parakeet" in categories_to_download:
            total_expected_bytes += PARAKEET_BYTES

        # Check disk space
        has_space, _, free_bytes = self._check_disk_space(total_expected_bytes)
        if not has_space:
            err = (
                f"Insufficient disk space: {total_expected_bytes / (1024*1024):.1f} MB required, "
                f"but only {free_bytes / (1024*1024):.1f} MB free (including safety buffer)."
            )
            logger.error(err)
            self._set_download_job(active=False, status="failed", error=err)
            for cat in categories_to_download:
                self._model_errors[cat] = err
            return

        self._set_download_job(total_bytes=total_expected_bytes)

        downloaded_so_far = 0

        try:
            # 1. Silero VAD
            if "vad" in categories_to_download:
                self._download_vad_asset(downloaded_so_far, total_expected_bytes, start_time)
                downloaded_so_far += SILERO_APPROX_BYTES

            # 2. CAM++ VoxCeleb
            if "diarization" in categories_to_download:
                self._download_cam_asset(downloaded_so_far, total_expected_bytes, start_time)
                downloaded_so_far += CAM_APPROX_BYTES

            # 3. faster-whisper
            if "transcription" in categories_to_download:
                self._download_whisper_asset(downloaded_so_far, total_expected_bytes, start_time)
                downloaded_so_far += WHISPER_APPROX_BYTES

            if "parakeet" in categories_to_download:
                self._download_parakeet_assets(downloaded_so_far, total_expected_bytes, start_time)

            # All downloads succeeded -> verify & initialize
            self._set_download_job(
                active=False,
                status="completed",
                progress_percent=100.0,
                downloaded_bytes=total_expected_bytes,
            )
            logger.info("Model download sequence completed successfully. Triggering initialization...")
            self.verify_all()

        except Exception as exc:
            logger.error("Model download failed with error: %s", exc, exc_info=True)
            self._set_download_job(
                active=False,
                status="failed",
                error=str(exc),
            )
            if model_category and model_category != "all":
                self._model_errors[model_category] = str(exc)
            else:
                for cat in categories_to_download:
                    self._model_errors[cat] = str(exc)

    def _stream_file_to_tmp(
        self,
        url: str,
        tmp_path: Path,
        base_downloaded: int,
        total_job_bytes: int,
        start_time: float,
    ) -> int:
        """Stream download a URL directly to a temporary file while updating global progress."""
        tmp_path.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(
            url,
            headers={"User-Agent": f"CallRizer/{self.settings.APP_VERSION} ({platform.system()})"},
        )

        bytes_written = 0
        chunk_size = 128 * 1024  # 128 KB chunks

        with urllib.request.urlopen(req, timeout=30) as resp, open(tmp_path, "wb") as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                bytes_written += len(chunk)

                current_total_downloaded = base_downloaded + bytes_written
                pct = (
                    min(99.0, (current_total_downloaded / total_job_bytes) * 100.0)
                    if total_job_bytes > 0
                    else 50.0
                )
                elapsed = max(0.1, time.time() - start_time)
                speed = current_total_downloaded / elapsed

                self._set_download_job(
                    downloaded_bytes=current_total_downloaded,
                    progress_percent=round(pct, 1),
                    speed_bytes_sec=round(speed, 1),
                )

        return bytes_written

    def _download_parakeet_assets(self, base_bytes: int, total_bytes: int, start_time: float) -> None:
        directory = parakeet_model_dir()
        directory.mkdir(parents=True, exist_ok=True)
        for name, (expected_size, expected_hash) in PARAKEET_FILES.items():
            final = directory / name
            temporary = directory / f"{name}.tmp"
            if final.is_file() and final.stat().st_size == expected_size:
                with final.open("rb") as model_file:
                    if hashlib.file_digest(model_file, "sha256").hexdigest() == expected_hash:
                        base_bytes += expected_size
                        continue
            try:
                size = self._stream_file_to_tmp(PARAKEET_URL + name, temporary, base_bytes, total_bytes, start_time)
                with temporary.open("rb") as model_file:
                    matches = hashlib.file_digest(model_file, "sha256").hexdigest() == expected_hash
                if size != expected_size or not matches:
                    raise ValueError(f"The downloaded Parakeet file {name} failed verification.")
                os.replace(temporary, final)
                base_bytes += expected_size
            finally:
                temporary.unlink(missing_ok=True)

    def _download_vad_asset(self, base_bytes: int, total_bytes: int, start_time: float) -> None:
        """Prepare or download the Silero VAD ONNX asset."""
        logger.info("Setting up Silero VAD asset...")
        vad_dir = self.settings.MODELS_DIR / "vad"
        vad_dir.mkdir(parents=True, exist_ok=True)
        target_file = vad_dir / "silero_vad_v6.onnx"

        # Check if already present bundled
        import faster_whisper.vad

        bundled = Path(faster_whisper.vad.get_assets_path()) / "silero_vad_v6.onnx"
        if bundled.exists() and bundled.stat().st_size > 500_000:
            shutil.copy2(bundled, target_file)
            logger.info("Copied bundled Silero VAD to %s", target_file)
            return

        # Download from raw if needed
        tmp_file = vad_dir / "silero_vad_v6.onnx.tmp"
        vad_url = "https://huggingface.co/Systran/faster-whisper-base/resolve/main/silero_vad_v6.onnx"
        try:
            self._stream_file_to_tmp(vad_url, tmp_file, base_bytes, total_bytes, start_time)
            if tmp_file.stat().st_size > 500_000:
                os.replace(tmp_file, target_file)
            else:
                raise ValueError("Silero VAD file is incomplete or truncated")
        except Exception:
            if tmp_file.exists():
                tmp_file.unlink(missing_ok=True)
            raise

    def _download_cam_asset(self, base_bytes: int, total_bytes: int, start_time: float) -> None:
        """Download CAM++ speaker embedding ONNX model into staging .tmp and verify before rename."""
        logger.info("Downloading CAM++ speaker embedding model (%s)...", CAM_FILENAME)
        diar_dir = self.settings.MODELS_DIR / "diarization"
        diar_dir.mkdir(parents=True, exist_ok=True)
        target_file = diar_dir / CAM_FILENAME
        tmp_file = diar_dir / f"{CAM_FILENAME}.tmp"

        try:
            self._stream_file_to_tmp(CAM_RESOLVE_URL, tmp_file, base_bytes, total_bytes, start_time)

            # Verification: Check size and test load ONNX session on tmp file
            if not tmp_file.exists() or tmp_file.stat().st_size < 25_000_000:
                raise ValueError(
                    f"CAM++ model is incomplete ({tmp_file.stat().st_size if tmp_file.exists() else 0} bytes)"
                )

            # Test ONNX session initialization to ensure file is uncorrupted
            import onnxruntime as ort

            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 1
            sess = ort.InferenceSession(str(tmp_file), sess_options=opts, providers=["CPUExecutionProvider"])
            if not sess.get_inputs() or not sess.get_outputs():
                raise ValueError("CAM++ ONNX model contains no valid inputs or outputs")

            # Atomically move into destination
            os.replace(tmp_file, target_file)
            logger.info("CAM++ speaker embedding model verified and installed at %s", target_file)

        except Exception:
            if tmp_file.exists():
                tmp_file.unlink(missing_ok=True)
            raise

    def _download_whisper_asset(self, base_bytes: int, total_bytes: int, start_time: float) -> None:
        """Download faster-whisper base model into isolated staging directory and atomically move."""
        size_name = self.settings.WHISPER_MODEL_SIZE
        whisper_dir = self.settings.MODELS_DIR / "whisper"
        whisper_dir.mkdir(parents=True, exist_ok=True)
        final_dir = whisper_dir / size_name

        staging_dir = whisper_dir / f"{size_name}_staging_{uuid.uuid4().hex[:6]}"
        staging_dir.mkdir(parents=True, exist_ok=True)

        logger.info("Downloading faster-whisper '%s' to staging dir %s...", size_name, staging_dir)
        downloaded_whisper_bytes = 0

        try:
            for filename, _ in WHISPER_FILES:
                file_url = f"{WHISPER_REPO_BASE}{size_name}/resolve/main/{filename}"
                dest_file = staging_dir / filename
                tmp_file = staging_dir / f"{filename}.tmp"

                curr_base = base_bytes + downloaded_whisper_bytes
                size = self._stream_file_to_tmp(file_url, tmp_file, curr_base, total_bytes, start_time)
                os.replace(tmp_file, dest_file)
                downloaded_whisper_bytes += size

            # Verification of all 4 required files in staging dir
            model_bin = staging_dir / "model.bin"
            cfg_file = staging_dir / "config.json"
            tok_file = staging_dir / "tokenizer.json"
            vocab_file = staging_dir / "vocabulary.txt"

            if not (model_bin.exists() and model_bin.stat().st_size > 50_000_000):
                raise ValueError("faster-whisper model.bin is missing or truncated")

            with open(cfg_file, "r", encoding="utf-8") as f:
                json.load(f)

            with open(tok_file, "r", encoding="utf-8") as f:
                json.load(f)

            if not vocab_file.exists() or vocab_file.stat().st_size == 0:
                raise ValueError("faster-whisper vocabulary.txt is missing or empty")

            # Replace final directory atomically
            if final_dir.exists():
                shutil.rmtree(final_dir, ignore_errors=True)
            shutil.move(str(staging_dir), str(final_dir))
            logger.info("faster-whisper '%s' verified and moved to %s", size_name, final_dir)

        except Exception:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            raise

    # -------------------------------------------------------------------------
    # 3. Initialization and Recovery
    # -------------------------------------------------------------------------

    def initialize_models(self, model_category: Optional[str] = None) -> SystemModelsResponse:
        """Initialize and verify loaded state in memory with detailed error diagnostics."""
        from app.transcription.vad import get_shared_vad_model
        from app.transcription.transcription_manager import transcription_manager

        logger.info("Executing model initialization (category: %s)...", model_category or "all")
        self._broadcast_event("model_initialization_started", {"category": model_category or "all"})

        # 1. Silero VAD
        if model_category in (None, "all", "vad"):
            self._model_loading["vad"] = True
            try:
                vad = get_shared_vad_model()
                # Run test inference on silent buffer
                test_audio = np.zeros(512, dtype=np.float32)
                _ = vad(test_audio, 512)
                self._model_errors.pop("vad", None)
                logger.info("Silero VAD initialized and verified in memory")
            except Exception as exc:
                err = f"Silero VAD initialization failed: {exc}"
                logger.error(err)
                self._model_errors["vad"] = err
            finally:
                self._model_loading["vad"] = False

        # 2. faster-whisper
        if not self.settings.is_production and model_category in (None, "all", "transcription"):
            self._model_loading["transcription"] = True
            try:
                engine = transcription_manager.whisper_engine
                engine.load_model()
                if not engine.is_loaded:
                    raise RuntimeError("WhisperEngine.load_model completed but model is not loaded")
                self._model_errors.pop("transcription", None)
                logger.info("faster-whisper initialized and verified in memory")
            except Exception as exc:
                err = f"faster-whisper initialization failed: {exc}"
                logger.error(err)
                self._model_errors["transcription"] = err
            finally:
                self._model_loading["transcription"] = False

        if model_category == "parakeet" or (
            model_category in (None, "all") and parakeet_files_ready(parakeet_model_dir())
        ):
            self._model_loading["parakeet"] = True
            try:
                transcription_manager.parakeet_engine.load_model()
                self._model_errors.pop("parakeet", None)
            except Exception as exc:
                self._model_errors["parakeet"] = f"Parakeet initialization failed: {exc}"
                logger.exception("Parakeet initialization failed")
            finally:
                self._model_loading["parakeet"] = False

        # 3. Diarization CAM++
        if model_category in (None, "all", "diarization"):
            self._model_loading["diarization"] = True
            try:
                embedder = transcription_manager.speaker_manager._embedding_engine
                path = embedder._resolve_model_path()
                if path and os.path.exists(path):
                    embedder._load_session(path)
                    if not embedder.is_available:
                        raise RuntimeError("CAM++ session loaded but is_available returned False")
                    self._model_errors.pop("diarization", None)
                    logger.info("CAM++ speaker embedding model initialized and verified in memory")
                else:
                    self._model_errors["diarization"] = "Model asset file not found on disk"
            except Exception as exc:
                err = f"CAM++ speaker embedding initialization failed: {exc}"
                logger.error(err)
                self._model_errors["diarization"] = err
            finally:
                self._model_loading["diarization"] = False

        status = self.get_status()
        if any(m.status == "failed" for m in status.models):
            self._broadcast_event("model_initialization_failed", status.model_dump())
        else:
            self._broadcast_event("model_initialization_completed", status.model_dump())
        self._broadcast_event("model_status", status.model_dump())
        return status

    def verify_all(self) -> SystemModelsResponse:
        """Alias for initialize_models to preserve existing REST API contracts."""
        return self.initialize_models(None)

    def reset_model_state(self, model_category: Optional[str] = None) -> SystemModelsResponse:
        """Clean up temporary files and reset error states."""
        if model_category:
            self._model_errors.pop(model_category, None)
        else:
            self._model_errors.clear()

        # Clean any leftover .tmp or staging directories
        models_dir = self.settings.MODELS_DIR
        if models_dir.exists():
            for tmp in models_dir.rglob("*.tmp"):
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
            for staging in (models_dir / "whisper").glob("*_staging_*") if (models_dir / "whisper").exists() else []:
                shutil.rmtree(staging, ignore_errors=True)

        return self.get_status()


model_service = ModelService()

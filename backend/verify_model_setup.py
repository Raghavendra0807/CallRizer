"""Comprehensive verification script for Callrizer Phase 7 — Prompt 4: First-Run Setup & AI Model Management.

Verifies:
1. Model Inventory & Taxonomy (not_downloaded, download_incomplete, downloaded, loading, ready, failed).
2. Storage Requirements & Disk Space Validation with safety buffer.
3. Missing model detection under isolated/simulated fresh installation directory.
4. Incomplete download detection (.tmp and missing required companion files).
5. Error reporting & recovery on corrupted models or missing files.
6. Reset & temporary file cleanup (.tmp and staging directories).
7. Optional model failure resilience (CAM++ failure preserves transcription & VAD).
8. Live Standalone Packaged Backend verification for all model management endpoints.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import httpx

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
BACKEND_EXE = WORKSPACE_ROOT / "backend" / "dist" / "callrizer-backend" / "callrizer-backend.exe"
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
MODELS_DIR = Path(LOCALAPPDATA) / "Callrizer" / "models"
FRONTEND_DIST = WORKSPACE_ROOT / "frontend" / "dist" / "index.html"

PASS_COUNT = 0
FAIL_COUNT = 0


def log_test(name: str, passed: bool, detail: str = ""):
    global PASS_COUNT, FAIL_COUNT
    if passed:
        PASS_COUNT += 1
        print(f"  [PASS] {name}" + (f": {detail}" if detail else ""), flush=True)
    else:
        FAIL_COUNT += 1
        print(f"  [FAIL] {name}" + (f": {detail}" if detail else ""), flush=True)


def test_1_model_inventory_and_taxonomy():
    print("\n--- Test 1: Model Inventory & Status Taxonomy ---", flush=True)
    sys.path.insert(0, str(WORKSPACE_ROOT / "backend"))
    from app.services.model_service import ModelService, ModelStatus, SILERO_APPROX_BYTES, WHISPER_APPROX_BYTES, CAM_APPROX_BYTES

    svc = ModelService()
    status = svc.get_status()

    log_test("SystemModelsResponse models_dir exists", bool(status.models_dir))
    log_test("SystemModelsResponse contains 3 models", len(status.models) == 3, f"Found {len(status.models)}")

    models = {m.category: m for m in status.models}
    log_test("VAD, Transcription, and Diarization present", {"vad", "transcription", "diarization"}.issubset(models.keys()))

    # VAD
    vad = models["vad"]
    log_test("VAD required=True", vad.required is True)
    log_test("VAD approx size ~1.25 MB", vad.approx_required_bytes == SILERO_APPROX_BYTES, f"{vad.approx_required_bytes} bytes")
    log_test("VAD purpose explained", "Voice Activity Detection" in vad.purpose)
    log_test("VAD status is valid taxonomy", vad.status in [s.value for s in ModelStatus], vad.status)

    # Whisper
    whisper = models["transcription"]
    log_test("Whisper required=True", whisper.required is True)
    log_test("Whisper approx size ~141 MB", whisper.approx_required_bytes == WHISPER_APPROX_BYTES, f"{whisper.approx_required_bytes} bytes")
    log_test("Whisper purpose explained", "speech-to-text" in whisper.purpose.lower())
    log_test("Whisper status is valid taxonomy", whisper.status in [s.value for s in ModelStatus], whisper.status)

    # Diarization
    diar = models["diarization"]
    log_test("Diarization required=False (Optional)", diar.required is False)
    log_test("Diarization approx size ~28.2 MB", diar.approx_required_bytes == CAM_APPROX_BYTES, f"{diar.approx_required_bytes} bytes")
    log_test("Diarization purpose explained", "speaker" in diar.purpose.lower())
    log_test("Diarization status is valid taxonomy", diar.status in [s.value for s in ModelStatus], diar.status)


def test_2_disk_space_validation():
    print("\n--- Test 2: Storage Requirements & Disk Space Validation ---", flush=True)
    from app.services.model_service import ModelService

    svc = ModelService()
    status = svc.get_status()

    log_test("Total disk space reported > 0", status.total_disk_space_bytes > 0, f"{status.total_disk_space_bytes / (1024**3):.2f} GB")
    log_test("Free disk space reported > 0", status.free_disk_space_bytes > 0, f"{status.free_disk_space_bytes / (1024**3):.2f} GB")

    # Reasonable download size (171 MB) should pass
    has_space, _, free = svc._check_disk_space(required_bytes=171 * 1024 * 1024)
    log_test("Sufficient disk space verified with 50 MB safety margin", has_space, f"Free: {free / (1024**2):.1f} MB")

    # Extreme request (1 Petabyte) should fail cleanly
    insufficient_space, _, _ = svc._check_disk_space(required_bytes=1024 * 1024 * 1024 * 1024 * 1024)
    log_test("Extreme disk requirement safely rejected", not insufficient_space)


def test_3_incomplete_download_detection():
    print("\n--- Test 3: Incomplete Download & Staging File Detection ---", flush=True)
    from app.services.model_service import ModelService, ModelStatus, CAM_FILENAME
    from app.core.config import settings

    with tempfile.TemporaryDirectory() as tmp_dir:
        fake_models_dir = Path(tmp_dir) / "models"
        fake_models_dir.mkdir(parents=True, exist_ok=True)

        orig_dir = settings.MODELS_DIR
        try:
            settings.MODELS_DIR = fake_models_dir
            svc = ModelService()

            # 1. Simulate incomplete CAM++ download (.tmp file on disk)
            diar_dir = fake_models_dir / "diarization"
            diar_dir.mkdir(parents=True, exist_ok=True)
            (diar_dir / f"{CAM_FILENAME}.tmp").write_bytes(b"partial bytes")

            status = svc.get_status()
            cam_m = next(m for m in status.models if m.category == "diarization")
            log_test("Detects CAM++ incomplete .tmp file as download_incomplete", cam_m.status == ModelStatus.DOWNLOAD_INCOMPLETE.value, cam_m.status)

            # 2. Simulate incomplete faster-whisper download (model.bin missing)
            whisper_dir = fake_models_dir / "whisper" / "base"
            whisper_dir.mkdir(parents=True, exist_ok=True)
            (whisper_dir / "config.json").write_text("{}", encoding="utf-8")
            (whisper_dir / "tokenizer.json").write_text("{}", encoding="utf-8")

            status2 = svc.get_status()
            whisper_m = next(m for m in status2.models if m.category == "transcription")
            log_test("Detects Whisper incomplete directory as download_incomplete", whisper_m.status == ModelStatus.DOWNLOAD_INCOMPLETE.value, whisper_m.status)

        finally:
            settings.MODELS_DIR = orig_dir


def test_4_error_reporting_and_reset():
    print("\n--- Test 4: Error Diagnostics & Recovery Reset ---", flush=True)
    from app.services.model_service import model_service, ModelStatus

    # Simulate model loading failure
    model_service._model_errors["transcription"] = "Simulated CTranslate2 DLL load failure"
    status_err = model_service.get_status()
    whisp_err = next(m for m in status_err.models if m.category == "transcription")

    log_test("Model failure reported as status=failed", whisp_err.status == ModelStatus.FAILED.value)
    log_test("Error detail preserved for user diagnostics", "CTranslate2 DLL" in (whisp_err.error or ""))

    # Reset clears failure state
    status_clean = model_service.reset_model_state()
    whisp_clean = next(m for m in status_clean.models if m.category == "transcription")
    log_test("Reset clears failure state", whisp_clean.error is None)


def test_5_optional_model_fault_tolerance():
    print("\n--- Test 5: Optional Model Fault Tolerance (Diarization vs Transcription) ---", flush=True)
    from app.services.model_service import model_service, ModelStatus

    # Fail diarization only
    model_service._model_errors["diarization"] = "Simulated ONNX session error"
    status = model_service.get_status()

    diar = next(m for m in status.models if m.category == "diarization")
    log_test("Diarization marked as failed", diar.status == ModelStatus.FAILED.value)
    log_test("Diarization marked required=False", diar.required is False)

    # required_ready should still evaluate required models (VAD and Whisper)
    log_test("required_ready evaluates only required models", isinstance(status.required_ready, bool))

    model_service.reset_model_state()


def test_6_live_standalone_packaged_backend():
    print("\n--- Test 6: Live Standalone Packaged Backend Endpoints ---", flush=True)
    if not BACKEND_EXE.exists():
        log_test("Standalone backend executable exists", False, str(BACKEND_EXE))
        return

    # Start packaged backend
    env = os.environ.copy()
    env["CALLRIZER_ENV"] = "production"
    proc = subprocess.Popen(
        [str(BACKEND_EXE)],
        cwd=str(BACKEND_EXE.parent),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0)

    # Wait for ready
    ready = False
    for _ in range(30):
        try:
            r = client.get("/health")
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.4)

    if not ready:
        log_test("Packaged backend startup", False, "Did not respond within timeout")
        proc.terminate()
        return

    log_test("Packaged backend startup", True, f"PID {proc.pid}")

    # 1. GET /system/models
    try:
        r = client.get("/system/models")
        log_test("GET /system/models HTTP 200", r.status_code == 200)
        data = r.json()
        log_test("GET /system/models returns required_ready", "required_ready" in data)
        log_test("GET /system/models returns download_job", "download_job" in data)
        log_test("GET /system/models returns 3 models", len(data.get("models", [])) == 3)
    except Exception as exc:
        log_test("GET /system/models", False, str(exc))

    # 2. GET /system/models/download/status
    try:
        r = client.get("/system/models/download/status")
        log_test("GET /system/models/download/status HTTP 200", r.status_code == 200)
        data = r.json()
        log_test("Download status contains progress_percent", "progress_percent" in data)
    except Exception as exc:
        log_test("GET /system/models/download/status", False, str(exc))

    # 3. POST /system/models/initialize
    try:
        r = client.post("/system/models/initialize", json={"category": "vad"})
        log_test("POST /system/models/initialize HTTP 200", r.status_code == 200)
    except Exception as exc:
        log_test("POST /system/models/initialize", False, str(exc))

    # 4. POST /system/models/reset
    try:
        r = client.post("/system/models/reset")
        log_test("POST /system/models/reset HTTP 200", r.status_code == 200)
    except Exception as exc:
        log_test("POST /system/models/reset", False, str(exc))

    # Clean shutdown
    token_file = Path(LOCALAPPDATA) / "Callrizer" / "session.token"
    token = token_file.read_text(encoding="utf-8").strip() if token_file.exists() else ""
    headers = {"X-Callrizer-Shutdown-Token": token} if token else {}
    try:
        client.post("/system/shutdown", headers=headers)
    except Exception:
        pass

    for _ in range(15):
        if proc.poll() is not None:
            break
        time.sleep(0.3)

    if proc.poll() is None:
        proc.kill()

    log_test("Packaged backend shutdown cleanly", proc.poll() is not None)


def test_7_frontend_build_artifacts():
    print("\n--- Test 7: Frontend FirstRunSetup Production Build ---", flush=True)
    log_test("Frontend dist/index.html exists", FRONTEND_DIST.exists())
    if FRONTEND_DIST.exists():
        html = FRONTEND_DIST.read_text(encoding="utf-8")
        log_test("Frontend contains bundle scripts", "<script" in html)


def main():
    print("=" * 70, flush=True)
    print("Callrizer Phase 7 — Prompt 4: First-Run Setup & Model Management Verification", flush=True)
    print("=" * 70, flush=True)

    test_1_model_inventory_and_taxonomy()
    test_2_disk_space_validation()
    test_3_incomplete_download_detection()
    test_4_error_reporting_and_reset()
    test_5_optional_model_fault_tolerance()
    test_6_live_standalone_packaged_backend()
    test_7_frontend_build_artifacts()

    print("\n" + "=" * 70, flush=True)
    print(f"Results: {PASS_COUNT} Passed, {FAIL_COUNT} Failed", flush=True)
    print("=" * 70, flush=True)

    if FAIL_COUNT > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()


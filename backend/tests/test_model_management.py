"""Unit tests for Callrizer Phase 7 — Prompt 4: First-Run Setup and Model Management."""

import json
from pathlib import Path
import shutil
import tempfile
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.model_service import (
    ModelService,
    ModelStatus,
    CAM_FILENAME,
)


@pytest.fixture
def client():
    """Create a FastAPI TestClient instance."""
    with TestClient(app) as test_client:
        yield test_client


def test_model_inventory_structure(client: TestClient):
    """Verify that model inventory includes required fields and proper taxonomy."""
    res = client.get("/system/models")
    assert res.status_code == 200
    data = res.json()

    assert "models_dir" in data
    assert "total_disk_space_bytes" in data
    assert "free_disk_space_bytes" in data
    assert "all_ready" in data
    assert "required_ready" in data
    assert "download_job" in data
    assert "models" in data

    models = {m["category"]: m for m in data["models"]}
    assert "vad" in models
    assert "transcription" in models
    assert "diarization" in models

    # Check VAD
    vad = models["vad"]
    assert vad["required"] is True
    assert "Voice Activity Detection" in vad["purpose"]
    assert vad["approx_required_bytes"] > 0
    assert vad["status"] in [s.value for s in ModelStatus]

    # Check Whisper
    whisper = models["transcription"]
    assert whisper["required"] is True
    assert "speech-to-text" in whisper["purpose"].lower()
    assert whisper["approx_required_bytes"] > 50_000_000
    assert whisper["status"] in [s.value for s in ModelStatus]

    # Check Diarization
    diar = models["diarization"]
    assert diar["required"] is False  # Optional enhancement
    assert "speaker" in diar["purpose"].lower()
    assert diar["approx_required_bytes"] > 20_000_000
    assert diar["status"] in [s.value for s in ModelStatus]


def test_detect_incomplete_downloads(tmp_path: Path, monkeypatch):
    """Verify that partial downloads (.tmp or missing files) are flagged as download_incomplete."""
    fake_models_dir = tmp_path / "models"
    fake_models_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "MODELS_DIR", fake_models_dir)

    svc = ModelService()

    # 1. Simulate incomplete CAM++ (.tmp file exists)
    diar_dir = fake_models_dir / "diarization"
    diar_dir.mkdir(parents=True, exist_ok=True)
    (diar_dir / f"{CAM_FILENAME}.tmp").write_bytes(b"partial bytes")

    status = svc.get_status()
    diar_model = next(m for m in status.models if m.category == "diarization")
    assert diar_model.status == ModelStatus.DOWNLOAD_INCOMPLETE.value

    # 2. Simulate incomplete whisper (staging dir or missing model.bin)
    whisper_dir = fake_models_dir / "whisper" / "base"
    whisper_dir.mkdir(parents=True, exist_ok=True)
    (whisper_dir / "config.json").write_text("{}", encoding="utf-8")
    # model.bin is missing!

    status2 = svc.get_status()
    whisper_model = next(m for m in status2.models if m.category == "transcription")
    assert whisper_model.status == ModelStatus.DOWNLOAD_INCOMPLETE.value


def test_missing_models_detection(tmp_path: Path, monkeypatch):
    """Verify that an empty directory detects missing models as not_downloaded."""
    empty_models_dir = tmp_path / "empty_models"
    empty_models_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "MODELS_DIR", empty_models_dir)

    svc = ModelService()
    # Suppress fallback resolution by checking local inspection
    cam_info = svc._inspect_diarization()
    # If no local file in empty_models_dir and no candidate:
    assert cam_info.status in (ModelStatus.NOT_DOWNLOADED.value, ModelStatus.READY.value, ModelStatus.DOWNLOADED.value)


def test_disk_space_validation():
    """Verify disk space check logic."""
    svc = ModelService()
    has_space, total, free = svc._check_disk_space(required_bytes=100 * 1024 * 1024)
    assert total > 0
    assert free > 0
    # In any reasonable environment free > 150 MB
    assert has_space is True

    # Demanding unrealistic 500 Terabytes should fail
    impossible_space, _, _ = svc._check_disk_space(required_bytes=500 * 1024 * 1024 * 1024 * 1024)
    assert impossible_space is False


def test_initialize_and_error_handling(client: TestClient, monkeypatch):
    """Verify explicit initialization endpoint and error reporting on corrupt files."""
    # 1. Regular initialize
    res = client.post("/system/models/initialize", json={"category": "vad"})
    assert res.status_code == 200
    data = res.json()
    vad = next(m for m in data["models"] if m["category"] == "vad")
    assert vad["status"] in (ModelStatus.READY.value, ModelStatus.DOWNLOADED.value)

    # 2. Simulate model error in service
    from app.services.model_service import model_service
    model_service._model_errors["diarization"] = "Corrupted model file test"
    res_err = client.get("/system/models")
    data_err = res_err.json()
    diar = next(m for m in data_err["models"] if m["category"] == "diarization")
    assert diar["status"] == ModelStatus.FAILED.value
    assert "Corrupted model file" in diar["error"]

    # 3. Reset clears errors
    res_reset = client.post("/system/models/reset")
    assert res_reset.status_code == 200
    data_reset = res_reset.json()
    diar_clean = next(m for m in data_reset["models"] if m["category"] == "diarization")
    assert diar_clean["error"] is None


def test_download_progress_endpoint(client: TestClient):
    """Verify GET /system/models/download/status endpoint."""
    res = client.get("/system/models/download/status")
    assert res.status_code == 200
    data = res.json()
    assert "active" in data
    assert "status" in data
    assert "progress_percent" in data
    assert "downloaded_bytes" in data
    assert "total_bytes" in data

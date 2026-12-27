"""Unit tests for system lifecycle and model management endpoints."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app


@pytest.fixture
def client():
    """Create a FastAPI TestClient instance."""
    with TestClient(app) as test_client:
        yield test_client


def test_get_system_models_status(client: TestClient):
    """Verify that GET /system/models returns structured inventory and disk stats."""
    response = client.get("/system/models")
    assert response.status_code == 200
    data = response.json()

    assert "models_dir" in data
    assert "total_disk_space_bytes" in data
    assert "free_disk_space_bytes" in data
    assert "all_ready" in data
    assert "models" in data
    assert isinstance(data["models"], list)
    assert len(data["models"]) >= 3

    categories = [m["category"] for m in data["models"]]
    assert "vad" in categories
    assert "transcription" in categories
    assert "diarization" in categories

    for m in data["models"]:
        assert "name" in m
        assert "status" in m
        assert m["status"] in (
            "ready",
            "downloaded",
            "not_downloaded",
            "download_incomplete",
            "loading",
            "failed",
            "available_on_disk",
            "missing",
            "error",
        )
        assert "file_present" in m
        assert "loaded_in_memory" in m
        assert "approx_required_bytes" in m


def test_verify_system_models(client: TestClient):
    """Verify that POST /system/models/verify successfully checks model files."""
    response = client.post("/system/models/verify")
    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert len(data["models"]) >= 3


def test_shutdown_unauthorized_without_token(client: TestClient):
    """Verify that POST /system/shutdown rejects requests lacking a valid token."""
    response = client.post("/system/shutdown")
    assert response.status_code == 401
    assert "Unauthorized" in response.json()["detail"]


def test_shutdown_unauthorized_with_invalid_token(client: TestClient):
    """Verify that POST /system/shutdown rejects requests with a wrong token."""
    headers = {"X-Callrizer-Shutdown-Token": "invalid_token_12345"}
    response = client.post("/system/shutdown", headers=headers)
    assert response.status_code == 401
    assert "Invalid shutdown authorization token" in response.json()["detail"]


def test_shutdown_authorized_and_idempotent(client: TestClient):
    """Verify that POST /system/shutdown succeeds with valid token and handles repeated requests."""
    valid_token = settings.SHUTDOWN_TOKEN
    assert valid_token is not None and len(valid_token) > 0

    # First shutdown request
    headers = {"X-Callrizer-Shutdown-Token": valid_token}
    response = client.post("/system/shutdown", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "shutting_down"

    # Second shutdown request (idempotent)
    repeat_response = client.post("/system/shutdown", headers=headers)
    assert repeat_response.status_code == 200
    repeat_data = repeat_response.json()
    assert repeat_data["status"] == "shutting_down"
    assert "already in progress" in repeat_data["message"]


def test_shutdown_bearer_token_authorization(client: TestClient):
    """Verify that Authorization: Bearer <token> is also accepted."""
    valid_token = settings.SHUTDOWN_TOKEN
    headers = {"Authorization": f"Bearer {valid_token}"}
    response = client.post("/system/shutdown", headers=headers)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "shutting_down"


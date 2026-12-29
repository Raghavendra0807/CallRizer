"""Tests for health and root endpoints."""

from app.core.config import settings


def test_root_endpoint(client):
    """Test GET / returns basic metadata."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert "app" in data
    assert "version" in data
    assert data["health_url"] == "/health"
    assert data["ws_url"] == "/ws"


def test_health_check_endpoint(client):
    """Test GET /health returns ok status and metrics."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "CallRizer Backend"
    assert data["version"] == settings.APP_VERSION
    assert "uptime_seconds" in data
    assert "active_websockets" in data
    assert isinstance(data["uptime_seconds"], (int, float))

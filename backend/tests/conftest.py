"""Pytest configuration and fixtures."""

import pytest
from starlette.testclient import TestClient
from app.main import create_app
from app.core.config import settings


@pytest.fixture(autouse=True)
def isolated_preferences(tmp_path, monkeypatch):
    """Keep API tests from changing the desktop user's settings or session token."""
    monkeypatch.setattr(settings, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(settings, "APP_DATA_DIR", tmp_path)


@pytest.fixture
def app():
    """Application instance fixture."""
    return create_app()


@pytest.fixture
def client(app):
    """TestClient fixture."""
    with TestClient(app) as test_client:
        yield test_client

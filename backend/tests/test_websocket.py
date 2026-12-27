"""Tests for WebSocket endpoint /ws."""

import json
from starlette.testclient import TestClient
from app.main import create_app


def test_websocket_connection_and_handshake():
    """Test connecting to /ws and receiving the initial welcome message."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        initial_msg = websocket.receive_json()
        assert initial_msg["type"] == "connection_established"
        assert initial_msg["payload"]["status"] == "ready"
        assert "server" in initial_msg["payload"]


def test_websocket_ping_pong():
    """Test sending a ping message and receiving a pong response."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        # Drain initial welcome
        _ = websocket.receive_json()

        # Send ping
        websocket.send_json({"type": "ping", "payload": {"timestamp": 123456.78}})
        response = websocket.receive_json()
        assert response["type"] == "pong"
        assert response["payload"]["client_timestamp"] == 123456.78
        assert "server_timestamp" in response["payload"]


def test_websocket_status_request():
    """Test querying server status via WebSocket."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        _ = websocket.receive_json()

        websocket.send_json({"type": "status_request", "payload": {}})
        response = websocket.receive_json()
        assert response["type"] == "status_response"
        assert response["payload"]["status"] == "healthy"
        assert response["payload"]["active_connections"] >= 1


def test_websocket_invalid_message():
    """Test sending malformed/invalid message structure."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        _ = websocket.receive_json()

        # Send raw invalid string
        websocket.send_text("not-a-json")
        response = websocket.receive_json()
        assert response["type"] == "error"

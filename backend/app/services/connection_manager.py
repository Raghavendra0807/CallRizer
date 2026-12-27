"""WebSocket connection manager for real-time frontend-backend communication."""

import json
from typing import Dict, List, Optional
from fastapi import WebSocket, status
from app.core.logging import logger


class ConnectionManager:
    """Manages active WebSocket client connections."""

    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket, subprotocol: Optional[str] = None) -> bool:
        """Accept an incoming WebSocket connection and register it."""
        try:
            await websocket.accept(subprotocol=subprotocol)
            self.active_connections.append(websocket)
            logger.info(
                "WebSocket client connected. Active connections: %d",
                len(self.active_connections),
            )
            return True
        except Exception as exc:
            logger.error("Failed to accept WebSocket connection: %s", exc)
            return False

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a disconnected WebSocket connection."""
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)
            logger.info(
                "WebSocket client disconnected. Active connections: %d",
                len(self.active_connections),
            )

    async def send_personal_message(self, message: Dict, websocket: WebSocket) -> None:
        """Send a JSON payload to a specific client."""
        try:
            await websocket.send_text(json.dumps(message))
        except Exception as exc:
            logger.error("Error sending message to client: %s", exc)
            self.disconnect(websocket)

    async def broadcast(self, message: Dict) -> None:
        """Broadcast a JSON message to all connected clients."""
        if not self.active_connections:
            return

        payload = json.dumps(message)
        disconnected: List[WebSocket] = []

        for connection in list(self.active_connections):
            try:
                await connection.send_text(payload)
            except Exception as exc:
                logger.warning("Error broadcasting to a client, marking for removal: %s", exc)
                disconnected.append(connection)

        for conn in disconnected:
            self.disconnect(conn)

    @property
    def connection_count(self) -> int:
        """Return the count of currently active connections."""
        return len(self.active_connections)

    async def close_all(self, code: int = 1001, reason: str = "Server shutting down") -> None:
        """Close all active client WebSocket connections cleanly."""
        for ws in list(self.active_connections):
            try:
                await ws.close(code=code, reason=reason)
            except Exception:
                pass
        self.active_connections.clear()


manager = ConnectionManager()

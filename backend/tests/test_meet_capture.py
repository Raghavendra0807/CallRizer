from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.api.meet_capture import EXTENSION_ORIGIN
from app.audio.audio_manager import audio_manager
from app.core.config import settings
from app.main import app
from app.transcription.transcription_manager import transcription_manager


def test_meet_pcm_is_single_use_and_uses_no_windows_audio(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_TOKEN", "test-desktop-token")
    headers = {"Authorization": "Bearer test-desktop-token"}
    audio_manager.stop()
    with (
        TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5000)) as client,
        patch.object(transcription_manager, "start") as start,
        patch.object(audio_manager.mic_engine, "start") as mic_start,
        patch.object(audio_manager.sys_engine, "start") as desktop_start,
    ):
        assert client.post("/meet/pair").status_code == 401
        code = client.post("/meet/pair", headers=headers).json()["code"]
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/meet/pcm", headers={"Origin": "https://example.com"}):
                pass
        with client.websocket_connect("/meet/pcm", headers={"Origin": EXTENSION_ORIGIN, "Host": "127.0.0.1:8000"}) as socket:
            socket.send_text(code)
            assert socket.receive_text() == "ready"
            assert audio_manager.get_status().system_audio.device_name == "Google Meet tab"
            assert client.post("/meet/pair", headers=headers).status_code == 409
            audio_manager.start()
            socket.send_bytes(bytes(3200))
            socket.send_bytes(bytes(25))
            assert socket.receive()["type"] == "websocket.close"
        assert audio_manager.sys_buffer.size == 0
        assert not audio_manager.get_status().active
        with client.websocket_connect("/meet/pcm", headers={"Origin": EXTENSION_ORIGIN, "Host": "127.0.0.1:8000"}) as socket:
            socket.send_text(code)
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_text()
            assert closed.value.code == 1008
        start.assert_called_once()
        mic_start.assert_not_called()
        desktop_start.assert_not_called()


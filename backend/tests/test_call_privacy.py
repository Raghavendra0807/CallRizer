import socket
import threading
import time

import numpy as np
import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer
from app.audio.audio_manager import audio_manager
from app.core.config import settings
from app.core.logging import logger
from app.intelligence.intelligence_manager import intelligence_manager
from app.main import create_app
from app.transcription.models import SpeechSegment, TranscriptSegment, TranscriptionConfiguration, TranscriptionState
from app.transcription.stream_processor import StreamProcessor

WS_URL = "ws://127.0.0.1:8000/ws"


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "ENV", "production")
    monkeypatch.setattr(settings, "LOCAL_TOKEN", "privacy-test-credential")
    monkeypatch.setattr(settings, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(settings, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(settings, "MODELS_DIR", tmp_path / "models")
    with TestClient(create_app(), base_url="http://127.0.0.1:8000") as client:
        yield client, {"Authorization": "Bearer privacy-test-credential"}


def test_desktop_connection_requires_credential_and_trusted_origin(desktop):
    client, auth = desktop
    assert client.get("/health").status_code == 200
    assert client.get("/attention/events").status_code == 401
    assert client.post("/transcription/start").status_code == 401
    assert client.get("/intelligence/insights", headers={**auth, "Origin": "https://example.com"}).status_code == 403
    assert client.get("/attention/events", headers={**auth, "Host": "example.com"}).status_code == 403
    response = client.get("/attention/events", headers={**auth, "Origin": "http://tauri.localhost"})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(WS_URL):
        pytest.fail("unauthenticated WebSocket connected")
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(
        WS_URL, subprotocols=["callrizer", "privacy-test-credential"], headers={"Origin": "https://example.com"}
    ):
        pytest.fail("foreign WebSocket origin connected")
    with client.websocket_connect(
        WS_URL, subprotocols=["callrizer", "privacy-test-credential"], headers={"Origin": "http://tauri.localhost"}
    ) as stream:
        assert stream.accepted_subprotocol == "callrizer"
        assert stream.receive_json()["type"] == "connection_established"


def test_desktop_release_only_offers_english_parakeet(desktop):
    client, auth = desktop
    model_info = client.get("/system/models", headers=auth).raise_for_status().json()
    assert {model["category"] for model in model_info["models"]} == {"vad", "parakeet", "diarization"}
    assert client.post("/transcription/start", json={"language": "hi"}, headers=auth).status_code == 422
    assert client.post("/transcription/start", json={"model_size": "base"}, headers=auth).status_code == 422


def test_alert_privacy_settings_survive_tray_quiet_mode(desktop, monkeypatch):
    from app.attention.attention_manager import attention_manager

    client, auth = desktop
    monkeypatch.setattr(attention_manager, "preferences", attention_manager.preferences.model_copy())
    previous = attention_manager.preferences
    try:
        saved = client.patch("/attention/preferences", json={
            "reply_window_seconds": 1, "show_popup_details": False,
        }, headers=auth).raise_for_status().json()
        assert saved["suppress_on_local_speech"] is False
        after_tray = client.patch("/attention/preferences", json={"quiet_mode": True}, headers=auth).raise_for_status().json()
        assert after_tray["reply_window_seconds"] == 1
        assert after_tray["show_popup_details"] is False
        assert after_tray["quiet_mode"] is True
        assert client.patch("/attention/preferences", json={"reply_window_seconds": -1}, headers=auth).status_code == 422
    finally:
        attention_manager.update_preferences(previous)


def test_desktop_transcription_start_passes_selected_devices(desktop, monkeypatch):
    from app.transcription.transcription_manager import transcription_manager

    client, auth = desktop
    start_calls = []

    def start(**options):
        start_calls.append(options)
        return transcription_manager.get_status()

    monkeypatch.setattr(transcription_manager, "start", start)
    client.post("/transcription/start", json={"microphone_id": "headset", "speaker_id": "meeting-output"}, headers=auth).raise_for_status()
    assert start_calls[0]["microphone_id"] == "headset"
    assert start_calls[0]["speaker_id"] == "meeting-output"
    assert start_calls[0]["config_override"].language == "en"


def test_stop_discards_call_content_and_keeps_identity(desktop, tmp_path, monkeypatch, caplog):
    client, auth = desktop
    attempts = []
    original_connect = socket.socket.connect

    def check_destination(sock, address):
        if isinstance(address, tuple) and address[0] not in {"127.0.0.1", "::1"}:
            attempts.append(address)
            raise AssertionError("Non-loopback connection during the call")
        return original_connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", check_destination)
    monkeypatch.setattr(logger, "propagate", True)
    client.patch("/intelligence/user-profile", headers=auth, json={"preferred_name": "Raghav"}).raise_for_status()
    existing_files = {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    samples = np.arange(1600, dtype=np.float32) / 1600
    now = time.monotonic()
    for buffer in (audio_manager.mic_buffer, audio_manager.sys_buffer):
        buffer.push(AudioChunk(samples.copy(), now, time.time(), 16000, 1, 0.1, buffer.stream_type))
    phrase = "Raghav, can you verify the private redwood marker?"
    intelligence_manager.process_segment(TranscriptSegment(
        id="privacy-test-segment", text=phrase, source="system_audio", start_time=now,
        end_time=now + 1, created_at=time.time(), duration=1,
        speaker_id="speaker_1", speaker_display_name="Test caller",
    ))
    assert phrase in client.get("/attention/events", headers=auth).text
    assert client.get("/intelligence/questions", headers=auth).json()
    with client.websocket_connect(WS_URL, subprotocols=["callrizer", "privacy-test-credential"]) as stream:
        assert stream.receive_json()["type"] == "connection_established"
        stop = client.post("/transcription/stop", headers=auth).raise_for_status()
        assert not stop.json()["active"]
        for _ in range(12):
            if stream.receive_json()["type"] == "session_cleared":
                break
        else:
            pytest.fail("the desktop did not receive the session clear event")
    assert not audio_manager.mic_buffer.get_recent()
    assert not audio_manager.sys_buffer.get_recent()
    assert client.get("/attention/events", headers=auth).json() == []
    assert client.get("/intelligence/questions", headers=auth).json() == []
    assert client.get("/intelligence/user-profile", headers=auth).json()["preferred_name"] == "Raghav"
    assert not attempts
    assert {p.relative_to(tmp_path): p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == existing_files
    assert phrase not in caplog.text


def test_inflight_inference_cannot_republish_after_stop():
    entered = threading.Event()
    release = threading.Event()
    emitted = []
    now = time.monotonic()
    speech = SpeechSegment(np.ones(1600, dtype=np.float32), "system_audio", now, now + 0.1)

    class SlowEngine:
        def transcribe_segment(self, segment, language):
            entered.set()
            if not release.wait(2):
                raise TimeoutError("Test did not release the inference worker")
            return [TranscriptSegment(
                id="late", text="private late transcript", source=segment.source,
                start_time=now, end_time=now + 0.1, created_at=time.time(), duration=0.1,
            )]

    processor = StreamProcessor("system_audio", AudioRingBuffer(), SlowEngine(),
                                TranscriptionConfiguration(), on_transcript=emitted.append)
    processor._set_status(TranscriptionState.RUNNING)
    worker = threading.Thread(target=processor._transcribe_and_emit, args=(speech,))
    processor._thread = worker
    worker.start()
    assert entered.wait(2)
    stopping = threading.Thread(target=processor.stop)
    stopping.start()
    try:
        assert processor._stop_event.wait(2)
    finally:
        release.set()
        stopping.join(3)
        worker.join(3)
    assert not stopping.is_alive()
    assert not worker.is_alive()
    assert not emitted

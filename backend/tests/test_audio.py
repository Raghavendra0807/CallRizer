"""Comprehensive automated tests for audio devices, capture engines, buffers, API, and WebSocket events."""

from unittest.mock import MagicMock, patch
import numpy as np
import pytest
from starlette.testclient import TestClient

from app.audio.audio_buffer import (
    AudioChunk,
    AudioRingBuffer,
    compute_audio_levels,
    resample_audio,
    to_mono,
)
from app.audio.devices import enumerate_audio_devices, get_loopback_device, get_microphone_device
from app.audio.audio_manager import AudioManager
from app.audio.models import StreamState
from app.main import create_app


# ---------------------------------------------------------
# Unit Tests: Audio Buffer & Level Calculations
# ---------------------------------------------------------

def test_compute_audio_levels():
    """Verify audio level calculation (RMS, peak, dB)."""
    # 1. Total silence
    silence = np.zeros(1600, dtype=np.float32)
    lvl_silence = compute_audio_levels(silence)
    assert lvl_silence.rms == 0.0
    assert lvl_silence.peak == 0.0
    assert lvl_silence.db == -60.0

    # 2. Full scale DC/sine
    full_scale = np.ones(1600, dtype=np.float32)
    lvl_full = compute_audio_levels(full_scale)
    assert lvl_full.rms == 1.0
    assert lvl_full.peak == 1.0
    assert lvl_full.db == 0.0

    # 3. Arbitrary signal
    signal = np.array([0.5, -0.5, 0.5, -0.5], dtype=np.float32)
    lvl_sig = compute_audio_levels(signal)
    assert 0.49 <= lvl_sig.rms <= 0.51
    assert lvl_sig.peak == 0.5
    assert -7.0 <= lvl_sig.db <= -5.0


def test_to_mono_and_resampling():
    """Verify stereo-to-mono downmixing and sample rate conversion."""
    # 2 channels, 4800 frames = 0.1s at 48000 Hz
    stereo = np.ones((4800, 2), dtype=np.float32) * 0.5
    mono = to_mono(stereo)
    assert mono.ndim == 1
    assert len(mono) == 4800
    assert np.allclose(mono, 0.5)

    # Resample 48000 Hz -> 16000 Hz (should result in 1600 samples)
    resampled = resample_audio(mono, src_rate=48000, dst_rate=16000)
    assert len(resampled) == 1600
    assert np.allclose(resampled, 0.5)


def test_audio_ring_buffer_bounded_limit():
    """Verify that the ring buffer maintains a bounded size and drops oldest chunks."""
    buf = AudioRingBuffer(max_chunks=5, stream_type="test")
    assert buf.size == 0
    assert buf.total_dropped == 0

    # Push 8 chunks
    for i in range(8):
        chunk = AudioChunk(
            data=np.full(1600, fill_value=i, dtype=np.float32),
            timestamp=float(i),
            wall_time=float(i),
            sample_rate=16000,
            channels=1,
            duration=0.1,
            stream_type="test",
        )
        buf.push(chunk)

    # Size should be clamped to max_chunks (5)
    assert buf.size == 5
    assert buf.total_captured == 8
    assert buf.total_dropped == 3

    # Oldest retained chunk should be chunk index 3 (0, 1, 2 dropped)
    recent = buf.get_recent()
    assert len(recent) == 5
    assert recent[0].timestamp == 3.0
    assert recent[-1].timestamp == 7.0

    # Test clear
    buf.clear()
    assert buf.size == 0
    assert buf.total_captured == 0


# ---------------------------------------------------------
# Unit Tests: Device Enumeration (Mocked)
# ---------------------------------------------------------

class MockDevice:
    def __init__(self, dev_id, name, channels=2, isloopback=False):
        self.id = dev_id
        self.name = name
        self.channels = channels
        self.isloopback = isloopback


def test_audio_device_enumeration_mocked():
    """Verify device enumeration cleanly separates physical mics and outputs."""
    mock_mics = [
        MockDevice("mic-1", "External USB Mic", 1),
        MockDevice("mic-2", "Built-in Mic Array", 2),
    ]
    mock_speakers = [
        MockDevice("spk-1", "Realtek Speakers", 2),
        MockDevice("spk-2", "Headphones", 2),
    ]

    with patch("soundcard.all_microphones", return_value=mock_mics), \
         patch("soundcard.all_speakers", return_value=mock_speakers), \
         patch("soundcard.default_microphone", return_value=mock_mics[0]), \
         patch("soundcard.default_speaker", return_value=mock_speakers[0]):

        devices = enumerate_audio_devices()

        assert len(devices.microphones) == 2
        assert len(devices.speakers) == 2
        assert devices.default_microphone_id == "mic-1"
        assert devices.default_speaker_id == "spk-1"
        assert devices.microphones[0].is_default is True
        assert devices.microphones[1].is_default is False
        assert devices.speakers[0].is_default is True


# ---------------------------------------------------------
# Unit Tests: Audio Manager State Machine & Partial Failures
# ---------------------------------------------------------

class DummyRecorder:
    def __init__(self, numframes=1600):
        self.samplerate = 16000
        self.numframes = numframes

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        pass

    def record(self, numframes):
        return np.zeros((numframes, 1), dtype=np.float32)


def test_loopback_falls_back_and_transcribes_right_channel_audio():
    from app.audio.system_audio import SystemAudioCaptureEngine

    buffer = AudioRingBuffer(max_chunks=5, stream_type="system_audio")
    engine = SystemAudioCaptureEngine(buffer)
    device = MockDevice("spk-id", "Stereo output", 2, isloopback=True)
    refused = MagicMock()
    refused.__enter__.side_effect = OSError("Format rejected at recorder start")
    fallback = MagicMock()
    fallback.__enter__.return_value = recorder = MagicMock(samplerate=44100)

    def capture(numframes):
        if recorder.record.call_count > 1:
            engine._stop_event.set()
        return np.column_stack((np.zeros(numframes), np.ones(numframes))).astype(np.float32)

    recorder.record.side_effect = capture
    device.recorder = MagicMock(side_effect=[refused, fallback])
    with patch("app.audio.system_audio.get_loopback_device", return_value=device):
        chunks = buffer.create_consumer_queue()
        engine._capture_worker("spk-id")
        chunk = chunks.get_nowait()
        assert chunks.empty()

    assert [call.kwargs for call in device.recorder.call_args_list] == [
        {"samplerate": 48000, "channels": 2, "blocksize": 14400},
        {"samplerate": 44100, "channels": 2, "blocksize": 13230},
    ]
    assert chunk.sample_rate == 16000
    assert len(chunk.data) == 1600
    assert np.allclose(chunk.data, 0.5)


def test_audio_manager_start_and_stop():
    """Verify coordinated start, stop, duplicate start prevention, and safe repeat stop."""
    mgr = AudioManager(sample_rate=16000)

    mock_mic = MockDevice("mic-id", "Mock Mic", 1)
    mock_mic.recorder = MagicMock(return_value=DummyRecorder())

    mock_lb = MockDevice("spk-id", "Mock Speaker Loopback", 2, isloopback=True)
    mock_lb.recorder = MagicMock(return_value=DummyRecorder())

    with patch("app.audio.microphone.get_microphone_device", return_value=mock_mic), \
         patch("app.audio.system_audio.get_loopback_device", return_value=mock_lb):

        # Initial state should be idle
        status = mgr.get_status()
        assert status.active is False
        assert status.microphone.state == StreamState.IDLE
        assert status.system_audio.state == StreamState.IDLE

        # Start capture
        status_start = mgr.start(microphone_id="mic-id", speaker_id="spk-id")
        assert status_start.active is True
        assert status_start.microphone.state in (StreamState.RUNNING, StreamState.STARTING)
        assert status_start.system_audio.state in (StreamState.RUNNING, StreamState.STARTING)

        # Duplicate start should be ignored safely
        status_dup = mgr.start(microphone_id="mic-id", speaker_id="spk-id")
        assert status_dup.active is True

        # Stop capture
        status_stop = mgr.stop()
        assert status_stop.active is False
        assert status_stop.microphone.state == StreamState.STOPPED
        assert status_stop.system_audio.state == StreamState.STOPPED

        # Safe repeated stop
        status_stop2 = mgr.stop()
        assert status_stop2.active is False


def test_audio_manager_partial_failure():
    """Verify that failure of microphone capture does not crash system audio capture."""
    mgr = AudioManager(sample_rate=16000)

    # Mic fails
    def faulty_mic_device(*args, **kwargs):
        raise RuntimeError("Microphone hardware disconnected")

    # Speaker succeeds
    mock_lb = MockDevice("spk-id", "Mock Speaker Loopback", 2, isloopback=True)
    mock_lb.recorder = MagicMock(return_value=DummyRecorder())

    with patch("app.audio.microphone.get_microphone_device", side_effect=faulty_mic_device), \
         patch("app.audio.system_audio.get_loopback_device", return_value=mock_lb):

        mgr.start()
        # Wait a moment for worker threads to initialize
        import time
        time.sleep(0.15)

        status = mgr.get_status()
        # Mic stream must reflect error
        assert status.microphone.state == StreamState.ERROR
        assert "Microphone hardware disconnected" in (status.microphone.error or "")
        # System stream must still run independently!
        assert status.system_audio.state == StreamState.RUNNING

        mgr.stop()


# ---------------------------------------------------------
# Integration Tests: FastAPI REST Endpoints & WebSocket Events
# ---------------------------------------------------------

def test_api_audio_endpoints(client):
    """Test REST endpoints: /audio/devices, /audio/status, /audio/start, /audio/stop."""
    mock_mics = [MockDevice("mic-1", "Mic Array", 1)]
    mock_spks = [MockDevice("spk-1", "Speakers", 2)]

    with patch("soundcard.all_microphones", return_value=mock_mics), \
         patch("soundcard.all_speakers", return_value=mock_spks), \
         patch("soundcard.default_microphone", return_value=mock_mics[0]), \
         patch("soundcard.default_speaker", return_value=mock_spks[0]):

        # 1. GET /audio/devices
        res_devices = client.get("/audio/devices")
        assert res_devices.status_code == 200
        data_devices = res_devices.json()
        assert "microphones" in data_devices
        assert "speakers" in data_devices
        assert len(data_devices["microphones"]) == 1
        assert data_devices["microphones"][0]["name"] == "Mic Array"

        # 2. GET /audio/status
        res_status = client.get("/audio/status")
        assert res_status.status_code == 200
        data_status = res_status.json()
        assert "active" in data_status
        assert "microphone" in data_status
        assert "system_audio" in data_status

        # 3. POST /audio/stop (safe when already stopped)
        res_stop = client.post("/audio/stop")
        assert res_stop.status_code == 200
        assert res_stop.json()["active"] is False


def test_websocket_audio_status_event():
    """Test requesting audio status via WebSocket protocol."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        # Drain initial welcome handshake
        _ = websocket.receive_json()

        # Send audio_status_request
        websocket.send_json({"type": "audio_status_request", "payload": {}})
        msg = websocket.receive_json()

        assert msg["type"] == "audio_status"
        payload = msg["payload"]
        assert "active" in payload
        assert "microphone" in payload
        assert "system_audio" in payload


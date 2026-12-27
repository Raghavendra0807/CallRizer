"""Comprehensive automated tests for Silero VAD, speech segmentation, Whisper engine, and dual transcription manager."""

from collections import namedtuple
import time
from unittest.mock import MagicMock, patch
import numpy as np
import pytest
from starlette.testclient import TestClient

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer
from app.audio.audio_manager import AudioManager
from app.main import create_app
from app.transcription.models import (
    SpeechSegment,
    TranscriptionConfiguration,
    TranscriptionState,
)
from app.transcription.speech_segmenter import SpeechSegmenter
from app.transcription.stream_processor import StreamProcessor
from app.transcription.transcription_manager import TranscriptionManager
from app.transcription.vad import SileroVAD
from app.transcription.whisper_engine import WhisperEngine, detect_optimal_device

# Mock namedtuple for Whisper segment
WhisperMockSeg = namedtuple("WhisperMockSeg", ["start", "end", "text", "avg_logprob", "no_speech_prob"])


# ---------------------------------------------------------
# Unit Tests: Silero VAD
# ---------------------------------------------------------

def test_vad_initialization_and_silence_detection():
    """Verify that Silero VAD detects silence and processes residual samples."""
    vad = SileroVAD(threshold=0.5)

    # 1. Silence chunk (1600 samples = 100 ms)
    silence = np.zeros(1600, dtype=np.float32)
    is_speech, max_prob, avg_prob = vad.process_chunk(silence)

    assert is_speech is False
    assert max_prob < 0.2
    assert avg_prob < 0.2

    # 2. Reset buffer
    vad.reset()
    assert len(vad._residual) == 0


def test_vad_speech_detection_mocked():
    """Verify VAD behavior when probabilities cross the threshold."""
    vad = SileroVAD(threshold=0.5)

    # Mock the internal model to return speech probability
    with patch.object(vad, "model") as model:
        model.session.run.return_value = (np.array([0.85, 0.90, 0.92]), vad._h, vad._c)
        chunk = np.ones(1600, dtype=np.float32)
        is_speech, max_prob, avg_prob = vad.process_chunk(chunk)
        assert is_speech is True
        assert max_prob == 0.92


def test_vad_preserves_state_between_chunks_and_clears_on_reset():
    vad = SileroVAD()
    with patch.object(vad, "model") as model:
        h = np.ones_like(vad._h)
        c = np.ones_like(vad._c)
        model.session.run.return_value = (np.array([0.9]), h, c)
        vad.process_chunk(np.ones(512, dtype=np.float32))
        vad.process_chunk(np.ones(512, dtype=np.float32))
        inputs = model.session.run.call_args.args[1]
        assert inputs["h"] is h
        assert inputs["c"] is c
        assert np.all(inputs["input"][0, :64] == 1)
        vad.reset()
        assert not np.any(vad._h)
        assert not np.any(vad._c)
        assert not np.any(vad._context)


# ---------------------------------------------------------
# Unit Tests: Speech Segmenter
# ---------------------------------------------------------

def test_speech_segmenter_pause_and_finalization():
    """Verify that SpeechSegmenter bridges short pauses and finalizes on silence threshold."""
    segmenter = SpeechSegmenter(
        source="microphone",
        vad_threshold=0.5,
        min_speech_duration_ms=200,
        min_silence_duration_ms=400,  # 4 chunks of 100ms silence = 400ms
        max_speech_duration_s=10.0,
    )

    # Mock VAD within segmenter
    with patch.object(segmenter.vad, "process_chunk") as mock_vad:
        # Feed 3 speech chunks (300 ms speech)
        mock_vad.return_value = (True, 0.85, 0.85)
        for i in range(3):
            chunk = AudioChunk(
                data=np.full(1600, 0.5, dtype=np.float32),
                timestamp=float(i) * 0.1,
                wall_time=float(i) * 0.1,
                sample_rate=16000,
                channels=1,
                duration=0.1,
                stream_type="microphone",
            )
            res = segmenter.process_chunk(chunk)
            assert res is None  # Should not finalize while speech is ongoing

        # Feed 2 silence chunks (200 ms pause < 400 ms min_silence) -> should NOT finalize yet
        mock_vad.return_value = (False, 0.05, 0.05)
        for i in range(3, 5):
            chunk = AudioChunk(
                data=np.zeros(1600, dtype=np.float32),
                timestamp=float(i) * 0.1,
                wall_time=float(i) * 0.1,
                sample_rate=16000,
                channels=1,
                duration=0.1,
                stream_type="microphone",
            )
            res = segmenter.process_chunk(chunk)
            assert res is None

        # Feed 2 more silence chunks (now total 400 ms silence) -> MUST finalize!
        for i in range(5, 7):
            chunk = AudioChunk(
                data=np.zeros(1600, dtype=np.float32),
                timestamp=float(i) * 0.1,
                wall_time=float(i) * 0.1,
                sample_rate=16000,
                channels=1,
                duration=0.1,
                stream_type="microphone",
            )
            res = segmenter.process_chunk(chunk)
            if res is not None:
                final_segment = res
                break

        assert final_segment is not None
        assert isinstance(final_segment, SpeechSegment)
        assert final_segment.source == "microphone"
        assert len(final_segment.audio) >= 4800  # at least the 3 speech chunks


def test_speech_segmenter_max_duration():
    """Verify that speech exceeding max_speech_duration_s forces segment finalization."""
    segmenter = SpeechSegmenter(
        source="system_audio",
        vad_threshold=0.5,
        min_speech_duration_ms=100,
        min_silence_duration_ms=500,
        max_speech_duration_s=0.5,  # 0.5s limit
    )

    with patch.object(segmenter.vad, "process_chunk", return_value=(True, 0.9, 0.9)):
        res = None
        for i in range(6):  # 6 * 0.1s = 0.6s > 0.5s
            chunk = AudioChunk(
                data=np.full(1600, 0.2, dtype=np.float32),
                timestamp=float(i) * 0.1,
                wall_time=float(i) * 0.1,
                sample_rate=16000,
                channels=1,
                duration=0.1,
                stream_type="system_audio",
            )
            seg = segmenter.process_chunk(chunk)
            if seg:
                res = seg
                break

        assert res is not None
        assert res.source == "system_audio"


# ---------------------------------------------------------
# Unit Tests: Whisper Engine (Mocked Inference)
# ---------------------------------------------------------

def test_whisper_engine_transcribe_mocked():
    """Verify transcription result parsing, monotonic timestamps, and confidence score."""
    engine = WhisperEngine(model_size="tiny", device="cpu", compute_type="int8")

    mock_model = MagicMock()
    mock_seg = WhisperMockSeg(
        start=0.1,
        end=1.4,
        text="Hello world from Callrizer",
        avg_logprob=-0.05,
        no_speech_prob=0.01,
    )
    mock_info = MagicMock(language="en", language_probability=0.99)
    mock_model.transcribe.return_value = ([mock_seg], mock_info)

    with patch.object(engine, "_model", mock_model):
        speech = SpeechSegment(
            audio=np.ones(16000, dtype=np.float32),
            source="microphone",
            start_time=100.5,
            end_time=102.0,
            sample_rate=16000,
        )

        results = engine.transcribe_segment(speech)
        assert len(results) == 1
        t_seg = results[0]
        assert t_seg.text == "Hello world from Callrizer"
        assert t_seg.source == "microphone"
        assert t_seg.start_time == 100.6  # 100.5 + 0.1
        assert t_seg.end_time == 101.9    # 100.5 + 1.4
        assert t_seg.language == "en"
        assert t_seg.confidence is not None
        assert t_seg.confidence > 0.9


def test_device_detection():
    """Verify fallback and detection logic for CPU/CUDA."""
    with patch("ctranslate2.get_cuda_device_count", return_value=0):
        dev, ctype = detect_optimal_device()
        assert dev == "cpu"
        assert ctype == "int8"


# ---------------------------------------------------------
# Unit Tests: Consumer Queue Bounded Overflow Policy
# ---------------------------------------------------------

def test_audio_buffer_consumer_queue_overflow():
    """Verify that AudioRingBuffer bounded consumer queues drop oldest unconsumed chunks when full."""
    buf = AudioRingBuffer(max_chunks=100, stream_type="microphone")
    consumer_q = buf.create_consumer_queue(maxsize=3)

    # Push 5 chunks
    for i in range(5):
        chunk = AudioChunk(
            data=np.zeros(1600, dtype=np.float32),
            timestamp=float(i),
            wall_time=float(i),
            sample_rate=16000,
            channels=1,
            duration=0.1,
            stream_type="microphone",
        )
        buf.push(chunk)

    # Queue size must be clamped to maxsize (3)
    assert consumer_q.qsize() == 3

    # Oldest chunks (0, 1) should have been evicted; remaining are 2, 3, 4
    c1 = consumer_q.get_nowait()
    c2 = consumer_q.get_nowait()
    c3 = consumer_q.get_nowait()
    assert c1.timestamp == 2.0
    assert c2.timestamp == 3.0
    assert c3.timestamp == 4.0

    buf.remove_consumer_queue(consumer_q)
    assert consumer_q not in buf._consumer_queues


# ---------------------------------------------------------
# Integration Tests: Transcription Manager & Stream Processors
# ---------------------------------------------------------

def test_transcription_manager_start_and_stop():
    """Verify coordinated start, duplicate prevention, and clean stop."""
    config = TranscriptionConfiguration(model_size="tiny", device="cpu", compute_type="int8")
    mgr = TranscriptionManager(config=config)

    # Mock whisper engine inside manager
    mock_engine = MagicMock()
    mock_engine.is_loaded = True
    mock_engine.model_size = "tiny"
    mock_engine.device = "cpu"
    mock_engine.compute_type = "int8"
    mgr.whisper_engine = mock_engine

    with patch("app.transcription.transcription_manager.audio_manager.get_status") as mock_audio_status:
        mock_audio_status.return_value = MagicMock(active=True)

        status = mgr.start()
        assert status.active is True
        assert status.microphone.state in (TranscriptionState.RUNNING, TranscriptionState.INITIALIZING)
        assert status.system_audio.state in (TranscriptionState.RUNNING, TranscriptionState.INITIALIZING)

        # Duplicate start should be ignored safely
        status_dup = mgr.start(config_override=TranscriptionConfiguration(model_size="small", language="en"))
        assert status_dup.active is True
        assert status_dup.model_size == "tiny"
        mock_engine.unload_model.assert_not_called()

        # Stop transcription
        status_stop = mgr.stop()
        assert status_stop.active is False
        assert status_stop.microphone.state == TranscriptionState.STOPPED
        assert status_stop.system_audio.state == TranscriptionState.STOPPED


def test_transcription_manager_partial_failure():
    """Verify that error in microphone stream does not halt system audio transcription."""
    config = TranscriptionConfiguration(model_size="tiny", device="cpu", compute_type="int8")
    mgr = TranscriptionManager(config=config)

    mock_engine = MagicMock()
    mock_engine.is_loaded = True
    mock_engine.model_size = "tiny"
    mock_engine.device = "cpu"
    mock_engine.compute_type = "int8"
    mgr.whisper_engine = mock_engine

    with patch("app.transcription.transcription_manager.audio_manager.get_status") as mock_audio_status:
        mock_audio_status.return_value = MagicMock(active=True)

        mgr.start()
        assert mgr.mic_processor is not None
        assert mgr.sys_processor is not None
        time.sleep(0.05)

        # Simulate error on microphone stream
        mgr.mic_processor._set_status(TranscriptionState.ERROR, error="Mic VAD buffer corrupted")

        status = mgr.get_status()
        assert status.microphone.state == TranscriptionState.ERROR
        assert "Mic VAD buffer corrupted" in (status.microphone.error or "")
        assert status.system_audio.state == TranscriptionState.RUNNING

        mgr.stop()


# ---------------------------------------------------------
# Integration Tests: REST API Endpoints & WebSocket Events
# ---------------------------------------------------------

def test_api_transcription_endpoints(client):
    """Test REST endpoints: /transcription/status, /transcription/metrics, /transcription/stop."""
    # 1. GET /transcription/status
    res_status = client.get("/transcription/status")
    assert res_status.status_code == 200
    data_status = res_status.json()
    assert "active" in data_status
    assert "microphone" in data_status
    assert "system_audio" in data_status

    # 2. GET /transcription/metrics
    res_metrics = client.get("/transcription/metrics")
    assert res_metrics.status_code == 200
    data_metrics = res_metrics.json()
    assert "microphone" in data_metrics
    assert "system_audio" in data_metrics

    # 3. POST /transcription/stop
    res_stop = client.post("/transcription/stop")
    assert res_stop.status_code == 200
    assert res_stop.json()["active"] is False


def test_transcription_can_switch_language_back_to_auto(client):
    from app.transcription.transcription_manager import transcription_manager

    config = TranscriptionConfiguration(language="en", vad_min_silence_duration_ms=700)
    with patch.object(transcription_manager, "config", config), patch.object(
        transcription_manager, "start", return_value=transcription_manager.get_status()
    ) as start:
        response = client.post("/transcription/start", json={"language": None})
        assert response.status_code == 200
        updated = start.call_args.kwargs["config_override"]
        assert updated.language is None
        assert updated.vad_min_silence_duration_ms == 700


def test_default_english_model_and_auto_language_fallback(client):
    from app.transcription.transcription_manager import transcription_manager

    config = TranscriptionConfiguration(model_size="parakeet", language="en")
    with patch.object(transcription_manager, "config", config), patch.object(
        transcription_manager, "start", return_value=transcription_manager.get_status()
    ) as start:
        assert client.post("/transcription/start", json={"model_size": "parakeet", "language": "es"}).status_code == 422
        assert client.post("/transcription/start", json={"language": None}).status_code == 200
        assert start.call_args.kwargs["config_override"].model_size == "base"
        assert start.call_args.kwargs["config_override"].language is None


def test_encode_english_names_uses_limited_model_vocabulary():
    from app.transcription.parakeet_engine import encode_names

    vocab = {"▁R": 251, "ag": 319, "h": 827, "av": 507, "▁Priya": 700, "▁You": 4}
    aliases = ["  raghav  ", "Priya", "Raghav", "Raghav / Priya", "You", "नाम"]
    assert encode_names(aliases, vocab) == "▁Priya/▁R ag h av"


def test_websocket_transcription_events():
    """Test requesting transcription status and metrics via WebSocket protocol."""
    app = create_app()
    client = TestClient(app)

    with client.websocket_connect("/ws") as websocket:
        # Drain initial welcome handshake
        _ = websocket.receive_json()

        # Send transcription_status_request
        websocket.send_json({"type": "transcription_status_request", "payload": {}})
        msg_status = websocket.receive_json()
        assert msg_status["type"] == "transcription_status"
        assert "active" in msg_status["payload"]
        assert "microphone" in msg_status["payload"]
        assert "system_audio" in msg_status["payload"]

        # Send transcription_metrics_request
        websocket.send_json({"type": "transcription_metrics_request", "payload": {}})
        msg_metrics = websocket.receive_json()
        assert msg_metrics["type"] == "transcription_metrics"
        assert "microphone" in msg_metrics["payload"]
        assert "system_audio" in msg_metrics["payload"]

"""Comprehensive tests for Phase 3 speaker diarization, attribution, clustering, and API endpoints."""

import time
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from app.diarization.alignment import align_words_to_speakers, format_word_tokens
from app.diarization.clustering import OnlineSpeakerClustering, SpeakerCluster
from app.diarization.embedding_engine import SpeakerEmbeddingEngine, compute_fbank
from app.diarization.models import (
    DiarizationMetrics,
    DiarizationStatusResponse,
    Speaker,
    SpeakerTurn,
)
from app.diarization.speaker_manager import SpeakerManager
from app.transcription.models import SpeechSegment, TranscriptionSource


# --- 1. Audio Preprocessing & Fbank Feature Extraction Tests ---

def test_compute_fbank_dimensions():
    """Verify that compute_fbank produces (num_frames, 80) dimensions and mean normalization."""
    # 1 second of 16 kHz audio (sine wave)
    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    audio = 0.5 * np.sin(2 * np.pi * 440.0 * t).astype(np.float32)

    feat = compute_fbank(audio, sample_rate=sr, n_mels=80)
    assert feat is not None
    assert feat.ndim == 2
    assert feat.shape[1] == 80
    # At 16 kHz with win_length=400, hop_length=160, 16000 samples produce ~98 frames
    assert 90 <= feat.shape[0] <= 110
    # Mean across time axis should be zero-centered due to CMN
    col_means = np.mean(feat, axis=0)
    assert np.allclose(col_means, 0.0, atol=1e-4)


def test_compute_fbank_short_audio():
    """Verify that compute_fbank safely returns None on audio shorter than window size."""
    short_audio = np.zeros(200, dtype=np.float32)
    feat = compute_fbank(short_audio, sample_rate=16000, win_length=400)
    assert feat is None


# --- 2. Speaker Embedding Engine Tests ---

def test_embedding_engine_short_audio_rejection():
    """Utterances shorter than min_duration must return None without running inference."""
    engine = SpeakerEmbeddingEngine(min_duration=0.4)
    # Audio of 0.2s (< 0.4s)
    short_audio = np.random.randn(3200).astype(np.float32) * 0.1
    emb = engine.extract_embedding(short_audio, sample_rate=16000)
    assert emb is None


def test_embedding_engine_silent_audio_rejection():
    """Near-zero silent audio must return None to avoid processing noise floor."""
    engine = SpeakerEmbeddingEngine(min_duration=0.4)
    silent_audio = np.zeros(16000, dtype=np.float32)
    emb = engine.extract_embedding(silent_audio, sample_rate=16000)
    assert emb is None


def test_embedding_engine_extract_mocked():
    """Test embedding extraction with a mock ONNX session returning a 512-dim vector."""
    with patch("os.path.exists", return_value=True), patch("onnxruntime.InferenceSession") as mock_session_cls:
        mock_sess = MagicMock()
        mock_sess.get_inputs.return_value = [MagicMock(name="x")]
        mock_sess.get_outputs.return_value = [MagicMock(name="embedding")]
        mock_sess.run.return_value = [np.ones((1, 512), dtype=np.float32)]
        mock_session_cls.return_value = mock_sess

        engine = SpeakerEmbeddingEngine(model_path="dummy_campplus.onnx", min_duration=0.4)
        sr = 16000
        audio = 0.3 * np.sin(2 * np.pi * 300 * np.linspace(0, 1.0, sr)).astype(np.float32)
        emb = engine.extract_embedding(audio, sample_rate=sr)

        assert emb is not None
        assert emb.shape == (512,)
        # L2 norm should be 1.0
        assert np.isclose(np.linalg.norm(emb), 1.0, atol=1e-4)
        assert engine.metrics["inference_count"] == 1


# --- 3. Online Speaker Clustering Tests ---

def test_clustering_predict_or_create():
    """Test online incremental clustering creates and matches centroids via cosine similarity."""
    clustering = OnlineSpeakerClustering(similarity_threshold=0.52)

    # Initial speaker
    vec1 = np.zeros(512, dtype=np.float32)
    vec1[0] = 1.0
    spk_id, display, conf, is_new = clustering.predict_or_create(vec1, duration=1.0)
    assert spk_id == "speaker_1"
    assert display == "Speaker 1"
    assert is_new is True
    assert clustering.speaker_count == 1

    # Same speaker: highly correlated vector (cosine similarity ~0.99 > 0.52)
    vec1_similar = vec1.copy()
    vec1_similar[1] = 0.05
    vec1_similar /= np.linalg.norm(vec1_similar)
    spk_id2, display2, conf2, is_new2 = clustering.predict_or_create(vec1_similar, duration=1.0)
    assert spk_id2 == "speaker_1"
    assert is_new2 is False
    assert conf2 > 0.90
    assert clustering.speaker_count == 1

    # Different speaker: orthogonal vector (cosine similarity ~0.0 < 0.52)
    vec2 = np.zeros(512, dtype=np.float32)
    vec2[10] = 1.0
    spk_id3, display3, conf3, is_new3 = clustering.predict_or_create(vec2, duration=1.0)
    assert spk_id3 == "speaker_2"
    assert display3 == "Speaker 2"
    assert is_new3 is True
    assert clustering.speaker_count == 2


def test_clustering_rename_and_reset():
    """Test renaming speaker and resetting cluster state."""
    clustering = OnlineSpeakerClustering(similarity_threshold=0.52)
    vec = np.zeros(512, dtype=np.float32)
    vec[0] = 1.0
    clustering.predict_or_create(vec, duration=1.0)

    # Rename
    renamed = clustering.rename_speaker("speaker_1", "Alice")
    assert renamed is True
    assert clustering.get_cluster("speaker_1").display_name == "Alice"

    # Non-existent rename
    assert clustering.rename_speaker("unknown_speaker", "Bob") is False

    # Reset
    clustering.reset()
    assert clustering.speaker_count == 0


# --- 4. Speaker Manager Tests ---

def test_speaker_manager_microphone_attribution():
    """Microphone audio must always attribute to local user ('You') without requiring embeddings."""
    mock_engine = MagicMock(spec=SpeakerEmbeddingEngine)
    mock_engine.is_available = True
    manager = SpeakerManager(embedding_engine=mock_engine)

    audio = np.random.randn(16000).astype(np.float32)
    segment = SpeechSegment(
        audio=audio,
        source=TranscriptionSource.MICROPHONE.value,
        start_time=1.0,
        end_time=2.0,
        sample_rate=16000,
    )

    spk_id, display_name, conf, status = manager.attribute_segment(segment)
    assert spk_id == "user"
    assert display_name == "You"
    assert conf == 1.0
    assert status == "assigned"
    # Embedding engine should not have been called for microphone
    mock_engine.extract_embedding.assert_not_called()

    user = manager.get_speaker("user")
    assert user is not None
    assert user.is_local_user is True
    assert user.segment_count == 1
    assert user.total_duration == 1.0


def test_speaker_manager_system_audio_attribution():
    """System audio should extract embeddings and cluster remote speakers."""
    mock_engine = MagicMock(spec=SpeakerEmbeddingEngine)
    mock_engine.is_available = True
    vec = np.zeros(512, dtype=np.float32)
    vec[0] = 1.0
    mock_engine.extract_embedding.return_value = vec

    detected_speakers = []
    manager = SpeakerManager(
        embedding_engine=mock_engine,
        on_speaker_detected=lambda s: detected_speakers.append(s),
    )

    audio = np.random.randn(16000).astype(np.float32)
    segment = SpeechSegment(
        audio=audio,
        source=TranscriptionSource.SYSTEM_AUDIO.value,
        start_time=5.0,
        end_time=6.5,
        sample_rate=16000,
    )

    spk_id, display_name, conf, status = manager.attribute_segment(segment)
    assert spk_id == "speaker_1"
    assert display_name == "Speaker 1"
    assert status == "assigned"
    assert len(detected_speakers) == 1
    assert detected_speakers[0].id == "speaker_1"


def test_speaker_manager_short_system_audio_fallback():
    """System audio yielding no embedding must gracefully fall back to 'unknown'."""
    mock_engine = MagicMock(spec=SpeakerEmbeddingEngine)
    mock_engine.is_available = True
    mock_engine.extract_embedding.return_value = None

    manager = SpeakerManager(embedding_engine=mock_engine)
    audio = np.random.randn(3200).astype(np.float32)  # 0.2s
    segment = SpeechSegment(
        audio=audio,
        source=TranscriptionSource.SYSTEM_AUDIO.value,
        start_time=10.0,
        end_time=10.2,
        sample_rate=16000,
    )

    spk_id, display_name, conf, status = manager.attribute_segment(segment)
    assert spk_id == "unknown"
    assert display_name == "Unknown Speaker"
    assert status == "unassigned"


def test_speaker_manager_rename():
    """Test renaming speakers through SpeakerManager."""
    manager = SpeakerManager()

    # Rename local user
    updated_user = manager.rename_speaker("user", "Host (Krishna)")
    assert updated_user is not None
    assert updated_user.display_name == "Host (Krishna)"

    # Pre-seed a remote cluster
    vec = np.zeros(512, dtype=np.float32)
    vec[0] = 1.0
    manager._clustering.predict_or_create(vec, duration=1.0)

    # Rename remote speaker
    updated_remote = manager.rename_speaker("speaker_1", "Bob")
    assert updated_remote is not None
    assert updated_remote.display_name == "Bob"

    speakers = manager.get_speakers()
    speaker_names = {s.id: s.display_name for s in speakers}
    assert speaker_names["user"] == "Host (Krishna)"
    assert speaker_names["speaker_1"] == "Bob"


# --- 5. Word Alignment Tests ---

def test_format_word_tokens():
    """Test faster-whisper word object transformation to serializable dicts."""
    mock_word = MagicMock()
    mock_word.word = "Hello"
    mock_word.start = 0.1
    mock_word.end = 0.4
    mock_word.probability = 0.95

    tokens = format_word_tokens([mock_word], offset_time=10.0)
    assert len(tokens) == 1
    assert tokens[0]["word"] == "Hello"
    assert tokens[0]["start"] == 10.1
    assert tokens[0]["end"] == 10.4
    assert tokens[0]["probability"] == 0.95


def test_align_words_to_speakers():
    """Test assigning speaker IDs to word tokens according to temporal turns."""
    words = [
        {"word": "Hi", "start": 1.0, "end": 1.4, "probability": 0.99},
        {"word": "there", "start": 1.5, "end": 1.9, "probability": 0.98},
        {"word": "Yes", "start": 3.0, "end": 3.4, "probability": 0.95},
    ]
    turns = [
        SpeakerTurn(speaker_id="speaker_1", speaker_display_name="Alice", start_time=0.8, end_time=2.5),
        SpeakerTurn(speaker_id="speaker_2", speaker_display_name="Bob", start_time=2.8, end_time=4.0),
    ]

    aligned = align_words_to_speakers(words, turns)
    assert len(aligned) == 3
    assert aligned[0]["speaker_id"] == "speaker_1"
    assert aligned[1]["speaker_id"] == "speaker_1"
    assert aligned[2]["speaker_id"] == "speaker_2"


# --- 6. REST API Endpoint Tests ---

def test_api_get_speakers(client):
    """GET /speakers returns initial speaker list with local user."""
    resp = client.get("/speakers")
    assert resp.status_code == 200
    data = resp.json()
    assert isinstance(data, list)
    assert any(s["id"] == "user" for s in data)


def test_api_rename_speaker(client):
    """PATCH /speakers/{speaker_id} updates speaker name."""
    resp = client.patch("/speakers/user", json={"display_name": "My Name"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["id"] == "user"
    assert data["display_name"] == "My Name"

    # Verify 404 on non-existent speaker
    resp404 = client.patch("/speakers/non_existent_speaker_xyz", json={"display_name": "Test"})
    assert resp404.status_code == 404


def test_api_diarization_status(client):
    """GET /diarization/status returns operational status and telemetry."""
    resp = client.get("/diarization/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "active" in data
    assert "speakers" in data
    assert "metrics" in data


def test_api_diarization_reset(client):
    """POST /diarization/reset clears speaker state."""
    resp = client.post("/diarization/reset")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"

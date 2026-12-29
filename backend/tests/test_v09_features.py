"""Tests for upgraded CallRizer features: cross-platform info, decisions, watchlist keywords,
auto-resolved alerts, snooze/feedback/ack-all, bookmarks, recap, and live call simulator."""

import pytest
from fastapi.testclient import TestClient

from app.attention.attention_manager import attention_manager
from app.core.config import get_default_appdata_dir, settings
from app.intelligence.intelligence_manager import intelligence_manager
from app.intelligence.models import UserProfileConfig
from app.main import app


@pytest.fixture
def client():
    intelligence_manager.reset()
    attention_manager.reset()
    prev_profile = intelligence_manager.user_profile.model_copy()
    prev_prefs = attention_manager.preferences.model_copy()
    with TestClient(app) as tc:
        yield tc
    intelligence_manager.update_user_profile(prev_profile)
    attention_manager.update_preferences(prev_prefs)
    intelligence_manager.reset()
    attention_manager.reset()


def test_system_info_is_cross_platform(client: TestClient):
    res = client.get("/system/info")
    assert res.status_code == 200
    info = res.json()
    assert info["app_name"] == "CallRizer"
    assert info["version"] == settings.APP_VERSION
    assert info["os_label"]
    assert info["audio_backend_label"]
    assert info["notification_label"]
    assert info["simulator_enabled"] is True
    # On macOS, default data dir must NOT contain AppData/Local
    data_dir = str(get_default_appdata_dir())
    if info["platform"] == "darwin":
        assert "Library/Application Support/CallRizer" in data_dir
        assert "AppData" not in data_dir


def test_simulator_runs_full_pipeline_and_auto_resolves(client: TestClient):
    client.patch("/intelligence/user-profile", json={
        "preferred_name": "Jay",
        "aliases": [],
        "watchlist_keywords": ["outage"],
    }).raise_for_status()

    # 1. Pre-context line
    r1 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Maya Chen",
        "source": "system_audio",
        "text": "Let's walk through the release checklist before Friday.",
    }).raise_for_status().json()
    assert r1["attention_event"] is None

    # 2. Direct question triggers high/critical alert with context snippet & breakdown
    r2 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Maya Chen",
        "source": "system_audio",
        "text": "Jay, can you share the revised launch date?",
    }).raise_for_status().json()
    ev = r2["attention_event"]
    assert ev is not None
    assert ev["requires_attention"] is True
    assert ev["context_snippet"] and "Maya Chen" in ev["context_snippet"]
    assert len(ev["score_breakdown"]) >= 2

    # 3. User replies on microphone -> question auto-resolves & alert clears
    r3 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "You",
        "source": "microphone",
        "text": "Yes, we are ready to launch on Friday morning.",
    }).raise_for_status().json()
    assert r3["answered_question"] is not None
    assert r3["answered_question"]["is_answered"] is True

    updated_ev = client.get(f"/attention/events/{ev['attention_event_id']}").raise_for_status().json()
    assert updated_ev["requires_attention"] is False
    assert updated_ev["notification_status"] == "dismissed"

    # 4. Watchlist keyword triggers alert even without user's name
    r4 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Priya Nair",
        "source": "system_audio",
        "text": "We just noticed an outage in the payments queue.",
    }).raise_for_status().json()
    kw_ev = r4["attention_event"]
    assert kw_ev is not None
    assert kw_ev["event_type"] == "keyword_match"
    assert kw_ev["matched_keyword"] == "outage"

    # 5. Decision extraction works
    r5 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Maya Chen",
        "source": "system_audio",
        "text": "We decided to roll back the payments worker to v2.4.",
    }).raise_for_status().json()
    assert r5["decision"] is not None
    decisions = client.get("/intelligence/decisions").raise_for_status().json()
    assert len(decisions) == 1

    # 6. Bookmark segment & check recap analytics
    seg_id = r5["segment"]["id"]
    bm = client.post(f"/intelligence/segments/{seg_id}/bookmark").raise_for_status().json()
    assert bm["bookmarked"] is True

    recap = client.get("/intelligence/recap").raise_for_status().json()
    assert recap["total_segments"] == 5
    assert recap["total_talk_seconds"] > 0
    assert len(recap["bookmarks"]) == 1
    assert recap["direct_questions_answered"] == 1
    assert len(recap["speaker_talk_time"]) >= 2

    # 7. Stop clears everything including decisions and segments
    client.post("/transcription/stop").raise_for_status()
    assert client.get("/intelligence/segments").raise_for_status().json() == []
    assert client.get("/intelligence/decisions").raise_for_status().json() == []
    assert client.get("/attention/events").raise_for_status().json() == []


def test_feedback_snooze_ack_all_and_manual_items(client: TestClient):
    client.patch("/intelligence/user-profile", json={"preferred_name": "Jay"}).raise_for_status()
    a1 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Alex",
        "source": "system_audio",
        "text": "Jay, can you review the API docs?",
    }).raise_for_status().json()["attention_event"]
    a2 = client.post("/intelligence/simulate/line", json={
        "speaker_name": "Sam",
        "source": "system_audio",
        "text": "Jay, could you share the latency graph?",
    }).raise_for_status().json()["attention_event"]

    # Snooze a1
    snoozed = client.post(f"/attention/events/{a1['attention_event_id']}/snooze", json={"minutes": 5}).raise_for_status().json()
    assert snoozed["snoozed_until"] is not None

    # False positive feedback dismisses a2 and updates quality metrics
    fb = client.post(f"/attention/events/{a2['attention_event_id']}/feedback", json={"feedback": "false_positive"}).raise_for_status().json()
    assert fb["feedback"] == "false_positive"
    assert fb["notification_status"] == "dismissed"

    metrics = client.get("/attention/metrics").raise_for_status().json()
    assert metrics["false_positives"] == 1
    assert metrics["total_surfaced"] == 2
    assert metrics["false_positive_rate_pct"] == 50.0

    # Acknowledge all clears remaining snoozed alert
    ack_res = client.post("/attention/events/acknowledge-all").raise_for_status().json()
    assert ack_res["acknowledged_count"] >= 1

    # Manual task creation & manual question toggle
    task = client.post("/intelligence/tasks", json={
        "title": "Send follow-up notes to design",
        "deadline_text": "Friday",
        "assign_to_user": True,
    }).raise_for_status().json()
    assert task["title"] == "Send follow-up notes to design"
    assert task["assigned_to"]["type"] == "user"

    scenarios = client.get("/intelligence/simulate/scenarios").raise_for_status().json()
    assert len(scenarios["scenarios"]) == 3


def test_smart_topic_rotation_filters_stop_words(client: TestClient):
    intelligence_manager.update_user_profile(UserProfileConfig(preferred_name="Jay"))
    lines = [
        "Let's discuss kubernetes cluster scaling metrics.",
        "The kubernetes autoscaler latency peaked around noon.",
        "We should check kubernetes memory quotas tomorrow.",
        "Switching gears to pricing invoices and enterprise billing.",
    ]
    for idx, text in enumerate(lines):
        client.post("/intelligence/simulate/line", json={
            "speaker_name": f"Speaker {idx % 2 + 1}",
            "source": "system_audio",
            "text": text,
        }).raise_for_status()

    topics = client.get("/intelligence/topics").raise_for_status().json()
    assert len(topics) >= 2
    assert "kubernetes" in topics[0]["keywords"]
    assert any("pricing" in t["keywords"] or "billing" in t["keywords"] for t in topics[1:])

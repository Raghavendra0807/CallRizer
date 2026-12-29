"""Tests for optional Groq GPT-OSS 120B / OpenAI-compatible AI Copilot service and /ai endpoints."""

import base64
import json
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.attention.attention_manager import attention_manager
from app.core.config import settings
from app.intelligence.intelligence_manager import intelligence_manager
from app.services.llm_service import AIConfigStored, llm_service
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(settings, "APP_DATA_DIR", tmp_path)
    monkeypatch.setattr(llm_service, "_loaded", True)
    monkeypatch.setattr(llm_service, "_config", AIConfigStored())
    monkeypatch.setattr(llm_service, "_total_requests", 0)
    monkeypatch.setattr(llm_service, "_total_latency_ms", 0.0)
    monkeypatch.setattr(llm_service, "_last_error", None)
    llm_service.clear_session_brief()
    intelligence_manager.reset()
    attention_manager.reset()
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("CALLRIZER_LLM_API_KEY", raising=False)
    with TestClient(app) as tc:
        yield tc
    intelligence_manager.reset()
    attention_manager.reset()
    llm_service.clear_session_brief()


def test_ai_defaults_off_and_masks_api_key(client: TestClient):
    cfg = client.get("/ai/config").raise_for_status().json()
    assert cfg["enabled"] is False
    assert cfg["provider"] == "groq"
    assert cfg["model"] == "openai/gpt-oss-120b"
    assert cfg["has_api_key"] is False
    assert "api_key" not in cfg

    saved = client.patch("/ai/config", json={
        "api_key": "gsk_super_secret_test_key_9988",
        "enabled": True,
    }).raise_for_status().json()
    assert saved["has_api_key"] is True
    assert "gsk_super_secret_test_key_9988" not in json.dumps(saved)
    assert saved["api_key_hint"].endswith("9988")

    # Clearing key removes it cleanly
    cleared = client.patch("/ai/config", json={"clear_api_key": True}).raise_for_status().json()
    assert cleared["has_api_key"] is False


def test_ai_fallbacks_work_offline_without_network(client: TestClient):
    client.patch("/intelligence/user-profile", json={"preferred_name": "Jay"}).raise_for_status()
    client.post("/intelligence/simulate/line", json={
        "speaker_name": "Maya Chen",
        "source": "system_audio",
        "text": "Jay, can you share the revised launch date?",
    }).raise_for_status()

    cu = client.post("/ai/catch-me-up", json={"window_seconds": 180}).raise_for_status().json()
    assert cu["engine"] == "local"
    assert cu["waiting_on_you"] is True
    assert len(cu["bullets"]) >= 1

    reply = client.post("/ai/suggest-reply", json={
        "alert_text": "Jay, can you share the revised launch date?",
        "speaker_name": "Maya Chen",
    }).raise_for_status().json()
    assert reply["engine"] == "local"
    assert len(reply["replies"]) == 2

    recap = client.post("/ai/recap").raise_for_status().json()
    assert recap["engine"] == "local"
    assert "slack_post" in recap
    assert "email_body" in recap


def test_groq_gpt_oss_120b_chat_and_transcribe_mocked(client: TestClient, monkeypatch):
    client.patch("/intelligence/user-profile", json={"preferred_name": "Jay"}).raise_for_status()
    client.patch("/ai/config", json={
        "enabled": True,
        "provider": "groq",
        "api_key": "gsk_test_1234567890",
        "model": "openai/gpt-oss-120b",
    }).raise_for_status()

    captured_calls = []

    class FakeResponse:
        def __init__(self, status_code, body):
            self.status_code = status_code
            self._body = body
            self.text = json.dumps(body)

        def json(self):
            return self._body

    class FakeClient:
        def __init__(self, timeout=20.0):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None, data=None, files=None):
            captured_calls.append({"url": url, "headers": headers, "json": json, "data": data, "files": files})
            if url.endswith("/audio/transcriptions"):
                return FakeResponse(200, {
                    "text": "Jay, can you verify the payments fix?",
                    "duration": 3.5,
                    "segments": [{"start": 0.0, "end": 3.5, "text": "Jay, can you verify the payments fix?"}],
                })
            user_content = (json or {}).get("messages", [{}])[-1].get("content", "")
            if "Meeting brief / notes:" in user_content and "Alert utterance:" in user_content:
                content = '```json\n{"replies":[{"label":"Direct","text":"Yes, checking payments now."},{"label":"Buy time","text":"Give me two minutes."}],"key_point":"Focus on Friday target."}\n```'
            elif "Detected tasks:" in user_content:
                content = '{"headline":"Launch review complete","highlights":["Payments check assigned"],"risks":["Timeline tight"],"slack_post":"*Recap*","email_subject":"Launch notes","email_body":"Hi team"}'
            elif "Utterance:" in user_content:
                content = '{"addresses_user":true,"urgency":"high","reason":"Direct question","clean_task_title":"Verify payments fix"}'
            else:
                content = '{"headline":"Maya asked about payments","bullets":["Payments check requested"],"waiting_on_you":true,"suggested_focus":"Confirm status"}'
            return FakeResponse(200, {"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr("app.services.llm_service.httpx.Client", FakeClient)

    # Set session brief and verify cleared on stop
    client.put("/ai/brief", json={"brief": "Launch is Friday 10am."}).raise_for_status()
    assert client.get("/ai/brief").json()["brief"] == "Launch is Friday 10am."

    # 1. Transcribe audio via Groq whisper-large-v3-turbo -> feeds real pipeline!
    audio_b64 = base64.b64encode(b"fake-wav-bytes").decode()
    tr = client.post("/ai/transcribe-file", json={
        "filename": "standup.wav",
        "content_base64": audio_b64,
        "speaker_name": "Maya Chen",
    }).raise_for_status().json()
    assert tr["model"] == "whisper-large-v3-turbo"
    assert tr["segments_ingested"] == 1
    assert tr["attention_events_total"] >= 1

    # 2. Catch Me Up uses openai/gpt-oss-120b with reasoning_effort
    cu = client.post("/ai/catch-me-up", json={"window_seconds": 180}).raise_for_status().json()
    assert cu["engine"] == "llm"
    assert cu["model"] == "openai/gpt-oss-120b"
    assert cu["waiting_on_you"] is True
    chat_call = next(c for c in captured_calls if c["url"].endswith("/chat/completions"))
    assert chat_call["json"]["reasoning_effort"] == "low"
    assert chat_call["headers"]["Authorization"] == "Bearer gsk_test_1234567890"

    # 3. Draft reply parses fenced JSON cleanly
    rep = client.post("/ai/suggest-reply", json={
        "alert_text": "Jay, can you verify the payments fix?",
        "speaker_name": "Maya Chen",
    }).raise_for_status().json()
    assert rep["engine"] == "llm"
    assert rep["replies"][0]["text"] == "Yes, checking payments now."

    # 4. Executive recap uses medium reasoning effort
    recap = client.post("/ai/recap").raise_for_status().json()
    assert recap["engine"] == "llm"
    assert recap["slack_post"] == "*Recap*"

    # 5. Stage-2 alert refinement
    ref = client.post("/ai/refine-alert", json={
        "text": "Jay, can you verify the payments fix?",
        "speaker_name": "Maya Chen",
    }).raise_for_status().json()
    assert ref["addresses_user"] is True
    assert ref["clean_task_title"] == "Verify payments fix"

    # 6. Test connection returns ok + latency
    test_res = client.post("/ai/test").raise_for_status().json()
    assert test_res["ok"] is True

    # 7. Stop clears session brief alongside call data
    client.post("/transcription/stop").raise_for_status()
    assert client.get("/ai/brief").json()["brief"] == ""

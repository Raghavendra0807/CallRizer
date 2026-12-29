"""REST endpoints for optional Groq / OpenAI-compatible AI Copilot features."""

import base64
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.intelligence import get_session_recap
from app.attention.attention_manager import attention_manager
from app.intelligence.intelligence_manager import intelligence_manager
from app.services.llm_service import AIConfigPublic, AIConfigUpdate, llm_service
from app.transcription.models import SegmentStatus, TranscriptSegment

router = APIRouter(prefix="/ai", tags=["AI Copilot"])


class BriefUpdateRequest(BaseModel):
    brief: str = Field(default="", max_length=4000)


class CatchMeUpRequest(BaseModel):
    window_seconds: int = Field(default=180, ge=0, le=7200)


class SuggestReplyRequest(BaseModel):
    alert_text: str = Field(..., min_length=1, max_length=1200)
    speaker_name: str = Field(default="Caller", max_length=120)
    context_snippet: Optional[str] = Field(default=None, max_length=1200)


class RefineAlertRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1200)
    speaker_name: str = Field(default="Caller", max_length=120)


class TranscribeFileRequest(BaseModel):
    filename: str = Field(default="recording.wav", max_length=200)
    content_base64: str = Field(..., min_length=1)
    language: Optional[str] = Field(default="en", max_length=12)
    speaker_name: str = Field(default="Recording", max_length=80)


def _user_name() -> str:
    return (intelligence_manager.user_profile.preferred_name or "You").strip() or "You"


@router.get("/config", response_model=AIConfigPublic)
def get_ai_config() -> AIConfigPublic:
    """Return masked AI Copilot settings and provider presets."""
    return llm_service.get_public_config()


@router.patch("/config", response_model=AIConfigPublic)
def update_ai_config(patch: AIConfigUpdate) -> AIConfigPublic:
    """Update AI provider, model, feature toggles, or API key (never returned in plaintext)."""
    try:
        return llm_service.update_config(patch)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


@router.post("/test")
def test_ai_connection() -> Dict[str, Any]:
    """Ping the configured AI provider and measure real round-trip latency."""
    try:
        return llm_service.test_connection()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/brief")
def get_meeting_brief() -> Dict[str, str]:
    """Get session-only meeting brief / agenda notes (wiped when session clears)."""
    return {"brief": llm_service.get_session_brief()}


@router.put("/brief")
def set_meeting_brief(req: BriefUpdateRequest) -> Dict[str, str]:
    """Store session-only meeting brief / agenda notes in RAM."""
    return {"brief": llm_service.set_session_brief(req.brief)}


@router.post("/catch-me-up")
def catch_me_up(req: CatchMeUpRequest = CatchMeUpRequest()) -> Dict[str, Any]:
    """Return a concise briefing of the last N seconds (or full call), with local fallback."""
    segments = intelligence_manager.get_segments()
    open_qs = [
        q.text
        for q in intelligence_manager.get_questions()
        if q.requires_response and not q.is_answered and q.question_type != "rhetorical"
    ]
    return llm_service.catch_me_up(
        segments=segments,
        window_seconds=req.window_seconds,
        user_name=_user_name(),
        open_questions=open_qs,
    )


@router.post("/suggest-reply")
def suggest_reply(req: SuggestReplyRequest) -> Dict[str, Any]:
    """Draft 2 concise, spoken-out-loud reply options for an incoming alert."""
    return llm_service.suggest_replies(
        alert_text=req.alert_text,
        speaker_name=req.speaker_name,
        context_snippet=req.context_snippet,
        segments=intelligence_manager.get_segments(),
        user_name=_user_name(),
    )


@router.post("/recap")
def executive_ai_recap() -> Dict[str, Any]:
    """Generate an executive meeting summary, Slack post, and follow-up email draft."""
    recap_data = get_session_recap()
    return llm_service.generate_executive_recap(
        recap_data=recap_data,
        segments=intelligence_manager.get_segments(),
        user_name=_user_name(),
    )


@router.post("/refine-alert")
def refine_alert(req: RefineAlertRequest) -> Dict[str, Any]:
    """Run optional Stage-2 LLM check on an ambiguous or compound utterance."""
    try:
        return llm_service.refine_utterance(
            text=req.text,
            speaker_name=req.speaker_name,
            user_name=_user_name(),
            recent_segments=intelligence_manager.get_segments(),
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/transcribe-file")
def transcribe_file(req: TranscribeFileRequest) -> Dict[str, Any]:
    """Transcribe an uploaded audio file via Groq/OpenAI Whisper and analyze it live."""
    try:
        raw_b64 = req.content_base64.split(",", 1)[-1]
        audio_bytes = base64.b64decode(raw_b64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid base64 audio payload.") from exc

    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Audio file is empty.")
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio file exceeds the 25 MB limit.")

    try:
        result = llm_service.transcribe_audio_bytes(
            filename=req.filename,
            audio_bytes=audio_bytes,
            language=req.language,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    raw_segments = result.get("segments") or []
    ingested = 0
    now_mono = time.monotonic()
    now_wall = time.time()

    if not raw_segments and result.get("text", "").strip():
        raw_segments = [{"text": result["text"].strip(), "start": 0.0, "end": float(result.get("duration") or 3.0)}]

    for idx, seg in enumerate(raw_segments):
        text = str(seg.get("text") or "").strip()
        if not text:
            continue
        start_s = float(seg.get("start") or 0.0)
        end_s = max(start_s + 0.5, float(seg.get("end") or start_s + 2.0))
        model = TranscriptSegment(
            id=str(uuid.uuid4()),
            text=text,
            source="system_audio",
            start_time=round(now_mono + start_s, 3),
            end_time=round(now_mono + end_s, 3),
            created_at=round(now_wall + idx * 0.01, 3),
            duration=round(end_s - start_s, 3),
            language=req.language or "en",
            confidence=0.95,
            status=SegmentStatus.FINAL,
            speaker_id="uploaded_recording",
            speaker_display_name=req.speaker_name.strip() or "Recording",
            speaker_confidence=1.0,
            attribution_status="manual",
        )
        intelligence_manager._broadcast_threadsafe({"type": "transcript_final", "payload": model.model_dump()})
        intelligence_manager.process_segment(model)
        ingested += 1

    return {
        "model": result["model"],
        "latency_ms": result["latency_ms"],
        "segments_ingested": ingested,
        "duration_seconds": round(float(result.get("duration") or 0.0), 1),
        "text_preview": result.get("text", "")[:240],
        "attention_events_total": attention_manager.get_status().total_events,
    }

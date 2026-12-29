"""REST API router for conversation intelligence, tasks, questions, and user profile."""

import time
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.logging import logger
from app.intelligence.intelligence_manager import intelligence_manager
from app.intelligence.models import (
    ConversationDecision,
    ConversationTopic,
    ExtractedQuestion,
    ExtractedTask,
    IntelligenceStatusResponse,
    TaskStatus,
    UserProfileConfig,
)
from app.transcription.models import SegmentStatus, TranscriptSegment

router = APIRouter(prefix="/intelligence", tags=["Intelligence"])


class TaskStatusUpdateRequest(BaseModel):
    """Payload to update an extracted task's status or details."""
    status: Optional[TaskStatus] = None
    deadline_text: Optional[str] = None


class ManualTaskCreateRequest(BaseModel):
    """Payload to capture a quick manual action item during a call."""
    title: str = Field(..., min_length=1, max_length=240)
    deadline_text: Optional[str] = Field(default=None, max_length=80)
    assign_to_user: bool = True


class QuestionUpdateRequest(BaseModel):
    """Payload to manually resolve or reopen a detected question."""
    is_answered: bool
    answer_text: Optional[str] = None


class SimulatedLineRequest(BaseModel):
    """Inject a synthetic utterance into the live intelligence pipeline (dev/demo only)."""
    speaker_name: str = Field(..., min_length=1, max_length=80)
    speaker_id: Optional[str] = Field(default=None, max_length=64)
    source: str = Field(default="system_audio")
    text: str = Field(..., min_length=1, max_length=600)
    duration: float = Field(default=3.0, ge=0.4, le=30.0)


@router.get("/status", response_model=IntelligenceStatusResponse)
def get_intelligence_status() -> IntelligenceStatusResponse:
    """Retrieve operational status and count metrics of the conversation intelligence engine."""
    return intelligence_manager.get_status()


@router.get("/tasks", response_model=List[ExtractedTask])
def list_tasks() -> List[ExtractedTask]:
    """Retrieve all structured action items and tasks extracted from the conversation."""
    return intelligence_manager.get_tasks()


@router.post("/tasks", response_model=ExtractedTask, status_code=status.HTTP_201_CREATED)
def create_task(req: ManualTaskCreateRequest) -> ExtractedTask:
    """Create a manual action item during a call and broadcast to connected views."""
    return intelligence_manager.create_manual_task(
        title=req.title,
        deadline_text=req.deadline_text,
        assign_to_user=req.assign_to_user,
    )


@router.patch("/tasks/{task_id}", response_model=ExtractedTask)
def update_task(task_id: str, req: TaskStatusUpdateRequest) -> ExtractedTask:
    """Update lifecycle status or deadline of an extracted task."""
    task = intelligence_manager.context.get_task(task_id)
    if not task:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Task '{task_id}' not found.",
        )
    if req.status is not None:
        task.status = req.status
    if req.deadline_text is not None:
        task.deadline_text = req.deadline_text.strip() or None
    intelligence_manager.context.register_task(task)
    intelligence_manager._broadcast_threadsafe({"type": "task_updated", "payload": task.model_dump()})
    return task


@router.get("/questions", response_model=List[ExtractedQuestion])
def list_questions() -> List[ExtractedQuestion]:
    """Retrieve all conversation questions and their answer resolution states."""
    return intelligence_manager.get_questions()


@router.patch("/questions/{question_id}", response_model=ExtractedQuestion)
def update_question(question_id: str, req: QuestionUpdateRequest) -> ExtractedQuestion:
    """Manually resolve or reopen a question and update any linked attention alert."""
    q = intelligence_manager.context.get_question(question_id)
    if not q:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Question '{question_id}' not found.",
        )
    q.is_answered = req.is_answered
    if req.is_answered:
        q.answer_text = (req.answer_text or "Marked answered manually").strip()
        q.answering_speaker_id = "user"
    else:
        q.answer_text = None
        q.answering_speaker_id = None
    intelligence_manager.context.register_question(q)
    intelligence_manager._broadcast_threadsafe({"type": "question_updated", "payload": q.model_dump()})
    if intelligence_manager.attention_manager and req.is_answered:
        intelligence_manager.attention_manager.process_question_event(q)
    return q


@router.get("/decisions", response_model=List[ConversationDecision])
def list_decisions() -> List[ConversationDecision]:
    """Retrieve all explicit decisions extracted during the active session."""
    return intelligence_manager.get_decisions()


@router.get("/topics", response_model=List[ConversationTopic])
def list_topics() -> List[ConversationTopic]:
    """Retrieve discussion topics tracked in the active session."""
    return intelligence_manager.get_topics()


@router.get("/segments", response_model=List[TranscriptSegment])
def list_segments() -> List[TranscriptSegment]:
    """Retrieve retained transcript segments from the active in-memory session."""
    return intelligence_manager.get_segments()


@router.post("/segments/{segment_id}/bookmark", response_model=TranscriptSegment)
def toggle_bookmark(segment_id: str) -> TranscriptSegment:
    """Toggle bookmark star on a transcript utterance in the active session."""
    updated = intelligence_manager.toggle_segment_bookmark(segment_id)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Segment '{segment_id}' not found.",
        )
    return updated


@router.get("/insights")
def get_conversation_insights() -> Dict[str, Any]:
    """Unified snapshot of tasks, questions, decisions, topics, and bookmarks."""
    return {
        "status": intelligence_manager.get_status().model_dump(),
        "tasks": [t.model_dump() for t in intelligence_manager.get_tasks()],
        "questions": [q.model_dump() for q in intelligence_manager.get_questions()],
        "decisions": [d.model_dump() for d in intelligence_manager.get_decisions()],
        "topics": [top.model_dump() for top in intelligence_manager.get_topics()],
    }


@router.get("/recap")
def get_session_recap() -> Dict[str, Any]:
    """Generate a live post-call recap with speaker talk-time analytics and pilot quality metrics."""
    segments = intelligence_manager.get_segments()
    tasks = intelligence_manager.get_tasks()
    questions = intelligence_manager.get_questions()
    decisions = intelligence_manager.get_decisions()
    topics = intelligence_manager.get_topics()

    speaker_totals: Dict[str, Dict[str, Any]] = {}
    total_duration = 0.0
    for seg in segments:
        sid = seg.speaker_id or ("user" if seg.source == "microphone" else "unknown")
        sname = seg.speaker_display_name or ("You" if sid == "user" else "Participant")
        dur = max(0.0, float(seg.duration or 0.0))
        total_duration += dur
        entry = speaker_totals.setdefault(
            sid,
            {
                "speaker_id": sid,
                "display_name": sname,
                "is_local_user": sid == "user" or seg.source == "microphone",
                "duration_seconds": 0.0,
                "turn_count": 0,
                "share_percent": 0.0,
            },
        )
        entry["duration_seconds"] = round(entry["duration_seconds"] + dur, 1)
        entry["turn_count"] += 1

    if total_duration > 0:
        for entry in speaker_totals.values():
            entry["share_percent"] = round((entry["duration_seconds"] / total_duration) * 100.0, 1)

    talk_time = sorted(speaker_totals.values(), key=lambda x: x["duration_seconds"], reverse=True)
    quality_metrics = (
        intelligence_manager.attention_manager.get_quality_metrics()
        if intelligence_manager.attention_manager
        else {}
    )
    direct_questions = [q for q in questions if q.question_type == "direct_to_user"]

    return {
        "generated_at": time.time(),
        "total_segments": len(segments),
        "total_talk_seconds": round(total_duration, 1),
        "speaker_talk_time": talk_time,
        "bookmarks": [s.model_dump() for s in segments if s.bookmarked],
        "tasks": [t.model_dump() for t in tasks],
        "decisions": [d.model_dump() for d in decisions],
        "topics": [t.model_dump() for t in topics],
        "questions": [q.model_dump() for q in questions],
        "direct_questions_total": len(direct_questions),
        "direct_questions_answered": sum(1 for q in direct_questions if q.is_answered),
        "direct_questions_open": sum(1 for q in direct_questions if not q.is_answered),
        "quality_metrics": quality_metrics,
    }


def _active_demo_name() -> str:
    raw = (intelligence_manager.user_profile.preferred_name or "").strip()
    if not raw or raw.casefold() == "you":
        return "Jay"
    return raw


@router.get("/simulate/scenarios")
def list_simulation_scenarios() -> Dict[str, Any]:
    """Return realistic multi-speaker test call scenarios (dev/demo mode only)."""
    if settings.is_production:
        raise HTTPException(status_code=403, detail="Call simulator is disabled in production builds.")
    name = _active_demo_name()
    configured = bool(
        intelligence_manager.user_profile.preferred_name
        and intelligence_manager.user_profile.preferred_name.strip().casefold() != "you"
    )
    return {
        "active_name": name,
        "profile_configured": configured,
        "scenarios": [
            {
                "id": "launch_review",
                "title": "Product launch review",
                "description": "Tests direct question, auto-resolution on reply, task assignment, decision extraction, and deadline change.",
                "lines": [
                    {"speaker_id": "speaker_1", "speaker_name": "Maya Chen", "source": "system_audio", "duration": 3.4,
                     "text": "Welcome everyone, let's check our release checklist for Friday's launch."},
                    {"speaker_id": "speaker_2", "speaker_name": "David Park", "source": "system_audio", "duration": 2.9,
                     "text": f"Before we start, {name} checked the onboarding metrics yesterday."},
                    {"speaker_id": "speaker_1", "speaker_name": "Maya Chen", "source": "system_audio", "duration": 3.8,
                     "text": f"{name}, can you walk us through the revised launch date?"},
                    {"speaker_id": "speaker_2", "speaker_name": "David Park", "source": "system_audio", "duration": 3.2,
                     "text": f"{name}, please prepare the final QA checklist by tomorrow."},
                    {"speaker_id": "user", "speaker_name": "You", "source": "microphone", "duration": 4.1,
                     "text": "Sure, we are green for Friday morning and I'll handle the QA checklist."},
                    {"speaker_id": "speaker_1", "speaker_name": "Maya Chen", "source": "system_audio", "duration": 3.6,
                     "text": "Awesome, we decided to ship the dark studio theme in v0.9."},
                    {"speaker_id": "speaker_2", "speaker_name": "David Park", "source": "system_audio", "duration": 2.8,
                     "text": "Actually let's move the QA checklist deadline to today end of day."},
                ],
            },
            {
                "id": "incident_triage",
                "title": "Production incident triage",
                "description": "Simulates an urgent outage call with watchlist keywords, high-priority questions, and action ownership.",
                "lines": [
                    {"speaker_id": "speaker_1", "speaker_name": "Priya Nair", "source": "system_audio", "duration": 3.5,
                     "text": "We're seeing elevated latency in production right after the payments deploy."},
                    {"speaker_id": "speaker_2", "speaker_name": "Sam Rivera", "source": "system_audio", "duration": 3.1,
                     "text": f"{name}, can you check the rollback script and share the error rate?"},
                    {"speaker_id": "speaker_1", "speaker_name": "Priya Nair", "source": "system_audio", "duration": 3.0,
                     "text": "Let's go with a staged rollback to release 2.4 while we inspect the logs."},
                    {"speaker_id": "user", "speaker_name": "You", "source": "microphone", "duration": 3.6,
                     "text": "Error rate peaked at 4.2 percent and is already dropping after rollback."},
                ],
            },
            {
                "id": "noise_filter",
                "title": "False-alert stress test",
                "description": "Validates CallRizer stays quiet on third-person mentions, rhetorical questions, and teammate tasks.",
                "lines": [
                    {"speaker_id": "speaker_1", "speaker_name": "Elena Gomez", "source": "system_audio", "duration": 2.8,
                     "text": f"{name} is already out of the loop on the billing migration."},
                    {"speaker_id": "speaker_2", "speaker_name": "Tom Wu", "source": "system_audio", "duration": 2.4,
                     "text": "Who knows why the legacy cache behaved like that?"},
                    {"speaker_id": "speaker_1", "speaker_name": "Elena Gomez", "source": "system_audio", "duration": 3.1,
                     "text": "Tom, could you review the staging config before Monday?"},
                    {"speaker_id": "speaker_2", "speaker_name": "Tom Wu", "source": "system_audio", "duration": 2.9,
                     "text": f"Sounds good, I sent the draft notes to {name} earlier."},
                ],
            },
        ],
    }


@router.post("/simulate/line")
def simulate_transcript_line(req: SimulatedLineRequest) -> Dict[str, Any]:
    """Run a synthetic utterance through the real transcript, intelligence, and attention pipeline."""
    if settings.is_production:
        raise HTTPException(status_code=403, detail="Call simulator is disabled in production builds.")
    source = "microphone" if req.source == "microphone" else "system_audio"
    speaker_id = req.speaker_id or ("user" if source == "microphone" else f"sim_{re_slug(req.speaker_name)}")
    speaker_name = "You" if source == "microphone" else req.speaker_name.strip()
    now_mono = time.monotonic()
    now_wall = time.time()

    # Register speaker in SpeakerManager so addressee resolution sees real participants
    if intelligence_manager.speaker_manager and source != "microphone":
        from app.diarization.models import Speaker
        existing = {s.id for s in intelligence_manager.speaker_manager.get_speakers()}
        if speaker_id not in existing:
            clustering = intelligence_manager.speaker_manager._clustering
            # Keep speaker list visible via direct lightweight entry without requiring ONNX model
            import numpy as np
            from app.diarization.clustering import SpeakerCluster
            with clustering._lock:
                if speaker_id not in clustering._clusters:
                    clustering._clusters[speaker_id] = SpeakerCluster(
                        speaker_id=speaker_id,
                        display_name=speaker_name,
                        initial_embedding=np.zeros(8, dtype=np.float32),
                        duration=req.duration,
                        timestamp=now_mono,
                    )
                    intelligence_manager._broadcast_threadsafe({
                        "type": "speaker_detected",
                        "payload": Speaker(
                            id=speaker_id,
                            display_name=speaker_name,
                            is_local_user=False,
                            first_seen=now_mono,
                            last_seen=now_mono,
                            total_duration=req.duration,
                            segment_count=1,
                            attribution_method="simulated",
                        ).model_dump(),
                    })
                else:
                    cluster = clustering._clusters[speaker_id]
                    cluster.segment_count += 1
                    cluster.total_duration += req.duration
                    cluster.last_seen = now_mono
    elif intelligence_manager.speaker_manager and source == "microphone":
        spk = intelligence_manager.speaker_manager._local_user
        spk.segment_count += 1
        spk.total_duration += req.duration
        spk.last_seen = now_mono

    segment = TranscriptSegment(
        id=str(uuid.uuid4()),
        text=req.text.strip(),
        source=source,
        start_time=round(now_mono - req.duration, 3),
        end_time=round(now_mono, 3),
        created_at=round(now_wall, 3),
        duration=round(req.duration, 3),
        language="en",
        confidence=0.98,
        status=SegmentStatus.FINAL,
        speaker_id=speaker_id,
        speaker_display_name=speaker_name,
        speaker_confidence=0.99 if source != "microphone" else 1.0,
        attribution_status="manual",
    )

    intelligence_manager._broadcast_threadsafe({
        "type": "transcript_final",
        "payload": segment.model_dump(),
    })
    result = intelligence_manager.process_segment(segment)
    return {
        "segment": segment.model_dump(),
        "question": result["question"].model_dump() if result.get("question") else None,
        "answered_question": result["answered_question"].model_dump() if result.get("answered_question") else None,
        "task": result["task"].model_dump() if result.get("task") else None,
        "decision": result["decision"].model_dump() if result.get("decision") else None,
        "matched_keyword": result.get("matched_keyword"),
        "attention_event": result["attention_event"].model_dump() if result.get("attention_event") else None,
    }


def re_slug(text: str) -> str:
    import re
    cleaned = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")
    return cleaned[:24] or "speaker"


@router.get("/user-profile", response_model=UserProfileConfig)
def get_user_profile() -> UserProfileConfig:
    """Retrieve the current local user identity and alias configuration."""
    return intelligence_manager.user_profile


@router.patch("/user-profile", response_model=UserProfileConfig)
def update_user_profile(profile: UserProfileConfig) -> UserProfileConfig:
    """Update preferred name and vocative aliases for addressee resolution."""
    from app.services.preferences_store import save_preferences
    save_preferences("identity", profile.model_dump())
    return intelligence_manager.update_user_profile(profile)


@router.post("/reset")
def reset_intelligence() -> Dict[str, str]:
    """Reset all conversation intelligence state for a new session."""
    intelligence_manager.reset()
    return {"status": "ok", "message": "Conversation intelligence state reset"}


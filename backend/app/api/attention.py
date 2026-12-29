"""REST API router for attention detection, prioritization, and user notifications."""

from typing import Any, Dict, List, Literal, Optional
from threading import Lock
from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.attention.attention_manager import attention_manager
from app.attention.models import (
    AttentionEvent,
    AttentionPreferences,
    AttentionStatusResponse,
    AttentionSummary,
    NotificationStatusResponse,
    PriorityLevel,
)
from app.intelligence.intelligence_manager import intelligence_manager

router = APIRouter(prefix="/attention", tags=["Attention"])
_preferences_lock = Lock()


class NotificationDeliveredRequest(BaseModel):
    """Payload reported when a native notification is delivered."""
    native_notification_id: Optional[int] = None


class NotificationFailureRequest(BaseModel):
    """Payload reported when a native notification delivery fails."""
    error: str = "Unknown notification delivery error"


class AttentionFeedbackRequest(BaseModel):
    """User quality signal on an attention alert."""
    feedback: Literal["helpful", "false_positive"]


class AttentionSnoozeRequest(BaseModel):
    """Snooze duration for an active alert."""
    minutes: int = Field(default=5, ge=1, le=60)


@router.get("/status", response_model=AttentionStatusResponse)
def get_attention_status() -> AttentionStatusResponse:
    """Retrieve operational status, event counts, and configured attention preferences."""
    return attention_manager.get_status()


@router.get("/events", response_model=List[AttentionEvent])
def list_attention_events(
    limit: int = Query(default=50, ge=1, le=200),
    priority: Optional[PriorityLevel] = Query(default=None),
) -> List[AttentionEvent]:
    """Retrieve recent attention events, optionally filtered by priority band."""
    return attention_manager.get_events(limit=limit, priority=priority)


@router.post("/events/acknowledge-all")
def acknowledge_all_attention_events() -> Dict[str, Any]:
    """Acknowledge every currently pending attention event."""
    count = attention_manager.acknowledge_all()
    return {"status": "ok", "acknowledged_count": count}


@router.post("/events/{event_id}/feedback", response_model=AttentionEvent)
def submit_attention_feedback(event_id: str, req: AttentionFeedbackRequest) -> AttentionEvent:
    """Record helpful/false_positive feedback to measure alert quality."""
    event = attention_manager.record_feedback(event_id, req.feedback)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.post("/events/{event_id}/snooze", response_model=AttentionEvent)
def snooze_attention_event(event_id: str, req: AttentionSnoozeRequest = AttentionSnoozeRequest()) -> AttentionEvent:
    """Temporarily snooze an active attention event."""
    event = attention_manager.snooze_event(event_id, minutes=req.minutes)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.get("/metrics")
def get_attention_quality_metrics() -> Dict[str, Any]:
    """Return pilot quality metrics including false-positive rate and score averages."""
    return attention_manager.get_quality_metrics()


@router.get("/events/{event_id}", response_model=AttentionEvent)
def get_attention_event(event_id: str) -> AttentionEvent:
    """Retrieve details and explanation for a specific attention event."""
    event = attention_manager.get_event_by_id(event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.post("/events/{event_id}/acknowledge", response_model=AttentionEvent)
def acknowledge_attention_event(event_id: str) -> AttentionEvent:
    """Acknowledge an attention event, suppressing repeated identical notifications."""
    event = attention_manager.acknowledge_event(event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.post("/events/{event_id}/dismiss", response_model=AttentionEvent)
def dismiss_attention_event(event_id: str) -> AttentionEvent:
    """Dismiss an attention event from active notification queues."""
    event = attention_manager.dismiss_event(event_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.post("/events/{event_id}/notification-delivered", response_model=AttentionEvent)
def report_notification_delivered(
    event_id: str,
    req: Optional[NotificationDeliveredRequest] = None,
) -> AttentionEvent:
    """Report that a native desktop notification was successfully shown to the user."""
    native_id = req.native_notification_id if req else None
    event = attention_manager.record_notification_delivered(event_id, native_id=native_id)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.post("/events/{event_id}/notification-failed", response_model=AttentionEvent)
def report_notification_failed(
    event_id: str,
    req: NotificationFailureRequest,
) -> AttentionEvent:
    """Report that native desktop notification delivery failed."""
    event = attention_manager.record_notification_failed(event_id, error=req.error)
    if not event:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Attention event '{event_id}' not found.",
        )
    return event


@router.get("/notification-status", response_model=NotificationStatusResponse)
def get_notification_status() -> NotificationStatusResponse:
    """Retrieve operational telemetry and metrics on desktop notification deliveries."""
    return attention_manager.get_notification_status()


@router.get("/preferences", response_model=AttentionPreferences)
def get_attention_preferences() -> AttentionPreferences:
    """Retrieve current user notification preferences and thresholds."""
    return attention_manager.preferences


@router.patch("/preferences", response_model=AttentionPreferences)
def update_attention_preferences(prefs: AttentionPreferences) -> AttentionPreferences:
    """Update user notification thresholds, toggles, and cooldown duration."""
    from app.services.preferences_store import save_preferences
    with _preferences_lock:
        merged = AttentionPreferences.model_validate({
            **attention_manager.preferences.model_dump(), **prefs.model_dump(exclude_unset=True),
        })
        save_preferences("attention", merged.model_dump())
        return attention_manager.update_preferences(merged)


@router.get("/summary", response_model=AttentionSummary)
def get_attention_summary() -> AttentionSummary:
    """Retrieve a deduplicated, actionable summary of user obligations and pending items."""
    tasks = intelligence_manager.get_tasks()
    questions = intelligence_manager.get_questions()
    return attention_manager.get_summary(tasks=tasks, questions=questions)


@router.post("/reset")
def reset_attention_state() -> Dict[str, Any]:
    """Reset all attention event history, cooldowns, and deduplication records."""
    attention_manager.reset()
    return {"status": "ok", "message": "Attention state reset."}


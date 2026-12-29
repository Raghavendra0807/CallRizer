"""Pydantic schemas and domain models for attention detection and prioritization."""

from enum import Enum
import time
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field

from app.intelligence.models import Addressee, AddresseeType


class PriorityLevel(str, Enum):
    """Attention priority bands determining interruption urgency."""
    CRITICAL = "critical"  # 85–100: Immediate user interruption
    HIGH = "high"          # 65–84:  High relevance to user
    MEDIUM = "medium"      # 35–64:  Relevant context, low urgency
    LOW = "low"            # 0–34:   Informational / passive observation


class NotificationRecommendation(str, Enum):
    """Recommended notification delivery strategy."""
    IMMEDIATE = "immediate"  # Surface immediately
    DELAYED = "delayed"      # Buffer until current turn finishes
    DIGEST = "digest"        # Batch into periodic digest
    SILENT = "silent"        # Record in history without interrupting
    SUPPRESS = "suppress"    # Filter out completely (e.g. rhetorical, duplicate)


class AttentionEventType(str, Enum):
    """Categorical type of conversational event requiring evaluation."""
    DIRECT_ADDRESS = "direct_address"
    DIRECT_QUESTION = "direct_question"
    TASK_ASSIGNED = "task_assigned"
    TASK_ACCEPTED = "task_accepted"
    TASK_DECLINED = "task_declined"
    DEADLINE_CHANGE = "deadline_change"
    UNANSWERED_QUESTION = "unanswered_question"
    KEYWORD_MATCH = "keyword_match"
    GENERAL_INSIGHT = "general_insight"


class NotificationStatus(str, Enum):
    """Lifecycle state of an attention event notification."""
    PENDING = "pending"
    RECOMMENDED = "recommended"
    NOTIFIED = "notified"
    ACKNOWLEDGED = "acknowledged"
    DISMISSED = "dismissed"
    SUPPRESSED = "suppressed"
    DIGESTED = "digested"
    FAILED = "failed"


class AttentionEvent(BaseModel):
    """Structured attention record evaluated for user interruption and prioritization."""
    attention_event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_event_id: str = Field(..., description="ID of source task, question, or segment")
    event_type: AttentionEventType = Field(..., description="Category of attention event")
    title: str = Field(..., description="Concise human-readable event title")
    description: str = Field(..., description="Contextual explanation of what occurred")
    spoken_text: Optional[str] = Field(default=None, description="Original words in the triggering transcript segment")
    context_snippet: Optional[str] = Field(default=None, description="1-2 preceding lines spoken before the trigger")
    score_breakdown: List[str] = Field(default_factory=list, description="Individual scoring factors for transparency")
    matched_keyword: Optional[str] = Field(default=None, description="Watchlist keyword that triggered this alert")
    priority: PriorityLevel = Field(..., description="Assigned priority band")
    score: float = Field(..., ge=0.0, le=100.0, description="Calculated attention score (0–100)")
    requires_attention: bool = Field(default=False, description="True if local user should attend to this")
    notification_recommendation: NotificationRecommendation = Field(..., description="Policy action")
    notification_reason: str = Field(..., description="Explainable rationale for score and recommendation")
    speaker_id: str = Field(..., description="Speaker who initiated this event")
    speaker_name: str = Field(..., description="Display name of speaking participant")
    addressee: Addressee = Field(..., description="Resolved recipient of statement/task")
    task_id: Optional[str] = Field(default=None, description="Linked ExtractedTask ID if applicable")
    question_id: Optional[str] = Field(default=None, description="Linked ExtractedQuestion ID if applicable")
    evidence_segment_ids: List[str] = Field(default_factory=list, description="Source transcript segment references")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    acknowledged: bool = Field(default=False, description="True if user has acknowledged this alert")
    feedback: Optional[str] = Field(default=None, description="'helpful' or 'false_positive' user signal")
    snoozed_until: Optional[float] = Field(default=None, description="Epoch timestamp until which alert is snoozed")
    notification_status: NotificationStatus = Field(default=NotificationStatus.PENDING)
    delivery_attempted_at: Optional[float] = Field(default=None, description="Timestamp of first native notification attempt")
    delivered_at: Optional[float] = Field(default=None, description="Timestamp when native OS notification confirmed delivered")
    delivery_error: Optional[str] = Field(default=None, description="Error details if native delivery failed")
    native_notification_id: Optional[int] = Field(default=None, description="Integer ID assigned by OS / plugin")


class AttentionPreferences(BaseModel):
    """Configurable user alert preferences and thresholds."""
    alert_on_direct_questions: bool = Field(default=True, description="Alert when directly addressed with a question")
    alert_on_assigned_tasks: bool = Field(default=True, description="Alert when a task is assigned to the user")
    alert_on_deadline_changes: bool = Field(default=True, description="Alert when task deadlines are updated or tightened")
    alert_on_unanswered_questions: bool = Field(default=True, description="Alert on persistent open questions")
    alert_on_commitments: bool = Field(default=True, description="Log commitments made by or to the user")
    alert_on_watchlist_keywords: bool = Field(default=True, description="Alert when custom watchlist keywords are heard")
    allow_medium_priority_alerts: bool = Field(default=False, description="Allow medium-priority events to trigger alerts")
    cooldown_seconds: int = Field(default=30, ge=5, le=300, description="Minimum seconds between identical alerts")
    enable_digest_mode: bool = Field(default=False, description="Group non-critical updates into digests")
    enable_native_notifications: bool = Field(default=True, description="Enable native OS desktop toast notifications")
    quiet_mode: bool = Field(default=False, description="Suppress all desktop interruptions while preserving attention history")
    quiet_mode_override_critical: bool = Field(default=True, description="Allow CRITICAL events to break through quiet mode")
    notification_sound: bool = Field(default=True, description="Play audio chime with notification")
    reply_window_seconds: float = Field(default=3.0, ge=0, le=5, allow_inf_nan=False)
    suppress_on_local_speech: bool = False
    show_popup_details: bool = True
    critical_threshold: float = Field(default=85.0, description="Minimum score for Critical band")
    high_threshold: float = Field(default=65.0, description="Minimum score for High band")
    medium_threshold: float = Field(default=35.0, description="Minimum score for Medium band")


class AttentionStatusResponse(BaseModel):
    """Operational status and summary metrics for the attention engine."""
    active: bool = True
    total_events: int = 0
    critical_events: int = 0
    high_events: int = 0
    medium_events: int = 0
    low_events: int = 0
    pending_notifications: int = 0
    acknowledged_events: int = 0
    preferences: AttentionPreferences = Field(default_factory=AttentionPreferences)


class NotificationStatusResponse(BaseModel):
    """Operational status of the desktop notification delivery subsystem."""
    active: bool = True
    native_notifications_enabled: bool = True
    quiet_mode: bool = False
    total_delivered: int = 0
    total_failed: int = 0
    pending_delivery: int = 0


class NotificationDeliveryReport(BaseModel):
    """Payload reported by frontend dispatcher upon OS notification attempt."""
    delivered: bool = True
    error: Optional[str] = None
    native_notification_id: Optional[int] = None
    timestamp: float = Field(default_factory=time.time)


class AttentionSummary(BaseModel):
    """Contextual summary of key developments and active user obligations."""
    generated_at: float = Field(default_factory=time.time)
    direct_questions_count: int = 0
    assigned_tasks_count: int = 0
    upcoming_deadlines: List[str] = Field(default_factory=list)
    key_developments: List[str] = Field(default_factory=list)
    open_action_items: List[Dict[str, Any]] = Field(default_factory=list)


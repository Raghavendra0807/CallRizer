"""Attention detection, prioritization, and notification management package."""

from app.attention.attention_manager import AttentionManager
from app.attention.cooldown_manager import CooldownManager
from app.attention.deduplication import DeduplicationTracker
from app.attention.models import (
    AttentionEvent,
    AttentionEventType,
    AttentionPreferences,
    AttentionStatusResponse,
    AttentionSummary,
    NotificationDeliveryReport,
    NotificationRecommendation,
    NotificationStatus,
    NotificationStatusResponse,
    PriorityLevel,
)
from app.attention.notification_policy import NotificationPolicyEngine
from app.attention.priority_classifier import PriorityClassifier
from app.attention.scoring_engine import AttentionScoringEngine
from app.attention.summary_engine import ContextualSummaryEngine

__all__ = [
    "AttentionEvent",
    "AttentionEventType",
    "AttentionManager",
    "AttentionPreferences",
    "AttentionStatusResponse",
    "AttentionSummary",
    "NotificationRecommendation",
    "NotificationStatus",
    "PriorityLevel",
    "NotificationPolicyEngine",
    "PriorityClassifier",
    "AttentionScoringEngine",
    "ContextualSummaryEngine",
    "CooldownManager",
    "DeduplicationTracker",
]

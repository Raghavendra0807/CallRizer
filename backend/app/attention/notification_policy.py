"""Notification policy engine determining delivery action (immediate, delayed, digest, silent, suppress)."""

from typing import Optional

from app.attention.models import (
    AttentionEventType,
    AttentionPreferences,
    NotificationRecommendation,
    PriorityLevel,
)
from app.intelligence.models import (
    ExtractedQuestion,
    ExtractedTask,
    QuestionType,
)


class NotificationPolicyEngine:
    """Evaluates priority, event type, and user preferences to recommend delivery actions."""

    def __init__(self, preferences: Optional[AttentionPreferences] = None) -> None:
        self.preferences = preferences or AttentionPreferences()

    def evaluate_policy(
        self,
        priority: PriorityLevel,
        event_type: AttentionEventType,
        requires_attention: bool,
        is_cooldown_suppressed: bool = False,
        task: Optional[ExtractedTask] = None,
        question: Optional[ExtractedQuestion] = None,
    ) -> NotificationRecommendation:
        """Determines the appropriate notification recommendation.

        Returns:
            NotificationRecommendation enum value.
        """
        # 1. Cooldown or duplicate suppression
        if is_cooldown_suppressed:
            return NotificationRecommendation.SUPPRESS

        # 2. Rhetorical questions must be SUPPRESS / SILENT (never interrupt)
        if question and question.question_type == QuestionType.RHETORICAL:
            return NotificationRecommendation.SUPPRESS

        # 3. Answered questions should be SILENT (or SUPPRESS if already logged)
        if question and question.is_answered:
            return NotificationRecommendation.SILENT

        # 4. User preference category toggles
        if event_type in (AttentionEventType.DIRECT_QUESTION, AttentionEventType.DIRECT_ADDRESS) and not self.preferences.alert_on_direct_questions:
            return NotificationRecommendation.SILENT
        if event_type == AttentionEventType.TASK_ASSIGNED and not self.preferences.alert_on_assigned_tasks:
            return NotificationRecommendation.SILENT
        if event_type == AttentionEventType.DEADLINE_CHANGE and not self.preferences.alert_on_deadline_changes:
            return NotificationRecommendation.SILENT
        if event_type == AttentionEventType.UNANSWERED_QUESTION and not self.preferences.alert_on_unanswered_questions:
            return NotificationRecommendation.SILENT
        if event_type == AttentionEventType.TASK_ACCEPTED and not self.preferences.alert_on_commitments:
            return NotificationRecommendation.SILENT
        if event_type == AttentionEventType.KEYWORD_MATCH and not self.preferences.alert_on_watchlist_keywords:
            return NotificationRecommendation.SILENT

        # 5. Quiet Mode & Native Notifications Toggle
        if not self.preferences.enable_native_notifications:
            return NotificationRecommendation.SILENT

        if self.preferences.quiet_mode:
            if priority == PriorityLevel.CRITICAL and self.preferences.quiet_mode_override_critical:
                return NotificationRecommendation.IMMEDIATE
            return NotificationRecommendation.SILENT

        # 6. Digest mode check
        if self.preferences.enable_digest_mode and priority in (PriorityLevel.MEDIUM, PriorityLevel.LOW):
            return NotificationRecommendation.DIGEST

        # 6. Priority-based recommendation
        if priority == PriorityLevel.CRITICAL:
            return NotificationRecommendation.IMMEDIATE

        if priority == PriorityLevel.HIGH:
            return NotificationRecommendation.IMMEDIATE

        if priority == PriorityLevel.MEDIUM:
            if self.preferences.allow_medium_priority_alerts:
                return NotificationRecommendation.DELAYED
            return NotificationRecommendation.SILENT

        # 7. Low priority (tasks assigned to others, general discussion, etc.)
        return NotificationRecommendation.SILENT


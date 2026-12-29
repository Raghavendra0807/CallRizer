"""Maps continuous attention scores and domain rules to structured priority bands."""

from typing import Optional, Tuple

from app.attention.models import (
    AttentionEventType,
    AttentionPreferences,
    PriorityLevel,
)
from app.intelligence.models import (
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    QuestionType,
    TaskStatus,
)


class PriorityClassifier:
    """Classifies numerical scores into priority bands with strict domain safety guardrails."""

    def __init__(self, preferences: Optional[AttentionPreferences] = None) -> None:
        self.preferences = preferences or AttentionPreferences()

    def classify_priority(
        self,
        score: float,
        event_type: AttentionEventType,
        task: Optional[ExtractedTask] = None,
        question: Optional[ExtractedQuestion] = None,
    ) -> Tuple[PriorityLevel, bool]:
        """Classify priority band and determine if user attention is required.

        Returns:
            Tuple of (PriorityLevel, requires_attention: bool).
        """
        # 1. Base Score Threshold Mapping
        if score >= self.preferences.critical_threshold:
            priority = PriorityLevel.CRITICAL
        elif score >= self.preferences.high_threshold:
            priority = PriorityLevel.HIGH
        elif score >= self.preferences.medium_threshold:
            priority = PriorityLevel.MEDIUM
        else:
            priority = PriorityLevel.LOW

        # 2. Domain Safety Guardrails & Overrides

        # Guardrail A: Rhetorical questions must ALWAYS be LOW
        if question and question.question_type == QuestionType.RHETORICAL:
            priority = PriorityLevel.LOW

        # Guardrail B: Answered questions must NEVER be High/Critical
        if question and question.is_answered:
            priority = PriorityLevel.LOW

        # Guardrail C: Tasks assigned to another remote speaker should normally be LOW
        if task and task.assigned_to.type == AddresseeType.SPECIFIC_SPEAKER and task.assigned_to.speaker_id != "user":
            if event_type != AttentionEventType.DEADLINE_CHANGE:
                priority = PriorityLevel.LOW

        # Guardrail C2: User's own accepted self-commitments should not interrupt the user
        if task and task.status == TaskStatus.ACCEPTED and task.assigned_by == "user":
            priority = PriorityLevel.LOW

        # Guardrail D: Ambiguous / Uncertain statements must NEVER exceed MEDIUM
        if task and task.status == TaskStatus.UNCERTAIN:
            if priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH):
                priority = PriorityLevel.MEDIUM

        # 3. Determine requires_attention flag
        if priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH):
            requires_attention = True
        elif priority == PriorityLevel.MEDIUM:
            requires_attention = self.preferences.allow_medium_priority_alerts
        else:
            requires_attention = False

        return priority, requires_attention


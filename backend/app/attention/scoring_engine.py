"""Attention scoring engine calculating explainable priority scores (0–100)."""

import re
from typing import Optional, Tuple

from app.attention.models import AttentionEventType, AttentionPreferences
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    IntentCategory,
    QuestionType,
    TaskStatus,
)


class AttentionScoringEngine:
    """Calculates weighted, multi-factor attention scores reflecting relevance and urgency."""

    def __init__(self, preferences: Optional[AttentionPreferences] = None) -> None:
        self.preferences = preferences or AttentionPreferences()

    def score_task_event(
        self,
        task: ExtractedTask,
        event_type: AttentionEventType,
        is_earlier_deadline: bool = False,
        is_acknowledged: bool = False,
    ) -> Tuple[float, str]:
        """Score an extracted task or task modification.

        Returns:
            Tuple of (clamped_score: float, reasoning: str).
        """
        score = 0.0
        reasons = []

        is_user_assignee = (task.assigned_to.type == AddresseeType.USER)
        is_group_assignee = (task.assigned_to.type == AddresseeType.GROUP)
        is_user_assigner = (task.assigned_by == "user")

        # 1. Base Event Type Score
        if event_type == AttentionEventType.DEADLINE_CHANGE:
            if is_earlier_deadline:
                score += 55.0
                reasons.append("Deadline moved earlier (+55)")
            else:
                score += 25.0
                reasons.append("Deadline modified (+25)")
        elif task.status == TaskStatus.ASSIGNED:
            if is_user_assignee:
                score += 45.0
                reasons.append("Actionable task assigned to user (+45)")
            else:
                score += 15.0
                reasons.append("Task assigned to remote participant (+15)")
        elif task.status == TaskStatus.PROPOSED:
            if is_group_assignee:
                score += 20.0
                reasons.append("Group responsibility proposed (+20)")
            else:
                score += 15.0
                reasons.append("Task proposed (+15)")
        elif task.status == TaskStatus.ACCEPTED:
            score += 25.0
            reasons.append("Task commitment recorded (+25)")
        elif task.status == TaskStatus.UNCERTAIN:
            score += 15.0
            reasons.append("Uncertain/ambiguous statement (+15)")
        else:
            score += 10.0
            reasons.append(f"Task status is {task.status.value} (+10)")

        # 2. Addressee Relevancy
        if is_user_assignee:
            score += 35.0
            reasons.append("Local user is designated owner (+35)")
        elif is_group_assignee:
            score += 10.0
            reasons.append("Group shared responsibility (+10)")
        elif task.assigned_to.type == AddresseeType.UNKNOWN:
            score += 5.0
            reasons.append("Unknown addressee (+5)")

        # 3. Urgency & Immediacy
        if task.deadline_text:
            dl_lower = task.deadline_text.lower()
            if any(term in dl_lower for term in ["today", "tomorrow", "eod", "asap", "urgent", "immediately"]):
                score += 15.0
                reasons.append(f"Immediate deadline: '{task.deadline_text}' (+15)")
            elif any(day in dl_lower for day in ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
                score += 10.0
                reasons.append(f"Target deadline: '{task.deadline_text}' (+10)")

        # 4. Mitigation & Penalties
        if is_user_assigner and not is_user_assignee and event_type != AttentionEventType.DEADLINE_CHANGE:
            score -= 20.0
            reasons.append("User initiated directive to another participant (-20)")

        if is_acknowledged:
            score -= 40.0
            reasons.append("Event previously acknowledged (-40)")

        if task.status == TaskStatus.UNCERTAIN:
            score = min(score, 45.0)
            reasons.append("Capped due to ambiguous task evidence (max 45)")

        final_score = max(0.0, min(100.0, round(score, 1)))
        return final_score, "; ".join(reasons)

    def score_question_event(
        self,
        question: ExtractedQuestion,
        is_acknowledged: bool = False,
    ) -> Tuple[float, str]:
        """Score an extracted question event.

        Returns:
            Tuple of (clamped_score: float, reasoning: str).
        """
        score = 0.0
        reasons = []

        is_user_addressee = (question.addressee.type == AddresseeType.USER)
        is_user_speaker = (question.speaker_id == "user")

        # 1. Base Question Type Score
        if question.question_type == QuestionType.RHETORICAL:
            score += 5.0
            reasons.append("Rhetorical observation (+5)")
        elif question.question_type == QuestionType.DIRECT_TO_USER:
            score += 50.0
            reasons.append("Direct question addressing user (+50)")
        elif question.question_type == QuestionType.GROUP:
            score += 20.0
            reasons.append("Question addressed to group (+20)")
        elif question.question_type == QuestionType.DIRECT_TO_OTHER:
            score += 10.0
            reasons.append("Question addressed to another participant (+10)")
        else:
            score += 15.0
            reasons.append("General conversational question (+15)")

        # 2. Addressee Factor
        if is_user_addressee and not is_user_speaker:
            score += 30.0
            reasons.append("User is the target recipient (+30)")

        # 3. Response Obligation
        if question.requires_response and not question.is_answered:
            score += 15.0
            reasons.append("Awaiting user response (+15)")

        # 4. Mitigation & Penalties
        if is_user_speaker:
            score -= 30.0
            reasons.append("Asked by local user (-30)")

        if question.is_answered:
            score -= 50.0
            reasons.append("Question already answered (-50)")

        if question.question_type == QuestionType.RHETORICAL:
            score = min(score, 10.0)
            reasons.append("Capped because rhetorical questions do not require response")

        if is_acknowledged:
            score -= 40.0
            reasons.append("Event previously acknowledged (-40)")

        final_score = max(0.0, min(100.0, round(score, 1)))
        return final_score, "; ".join(reasons)


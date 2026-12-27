"""Event fingerprinting, duplicate detection, and material escalation tracking."""

import hashlib
import re
import time
from typing import Dict, Optional, Tuple

from app.attention.models import AttentionEventType, PriorityLevel
from app.intelligence.models import (
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    TaskStatus,
)


def normalize_text(text: str) -> str:
    """Normalize text by lowercasing and stripping non-alphanumeric characters."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


# Relative urgency ranks for deadline terms (lower index = more urgent/earlier)
DEADLINE_URGENCY_RANK = {
    "asap": 1,
    "immediately": 1,
    "right now": 1,
    "today": 2,
    "eod": 2,
    "end of day": 2,
    "tonight": 2,
    "tomorrow": 3,
    "tomorrow morning": 3,
    "tomorrow afternoon": 3,
    "tomorrow eod": 3,
    "monday": 10,
    "tuesday": 11,
    "wednesday": 12,
    "thursday": 13,
    "friday": 14,
    "saturday": 15,
    "sunday": 16,
    "next week": 20,
    "end of week": 14,
    "end of month": 30,
}


def get_deadline_urgency(deadline_text: Optional[str]) -> int:
    """Returns a relative numeric urgency score (lower is earlier/more urgent)."""
    if not deadline_text:
        return 999
    text_lower = deadline_text.lower().strip()
    for phrase, rank in DEADLINE_URGENCY_RANK.items():
        if phrase in text_lower:
            return rank
    return 100


def is_deadline_tightened(old_deadline: Optional[str], new_deadline: Optional[str]) -> bool:
    """True if new_deadline is sooner/tighter than old_deadline."""
    if not old_deadline or not new_deadline:
        return False
    old_rank = get_deadline_urgency(old_deadline)
    new_rank = get_deadline_urgency(new_deadline)
    return new_rank < old_rank


class DeduplicationTracker:
    """Tracks event fingerprints, timestamps, and material changes across a session."""

    def __init__(self) -> None:
        # Fingerprint -> dict of metadata {last_seen, last_score, deadline_text, status, acknowledged}
        self._fingerprints: Dict[str, dict] = {}

    def compute_task_fingerprint(self, task: ExtractedTask) -> str:
        """Generate fingerprint based on task identifier or normalized title."""
        if task.task_id:
            return f"task:{task.task_id}"
        norm = normalize_text(task.title)
        return f"task:{norm}"

    def compute_question_fingerprint(self, question: ExtractedQuestion) -> str:
        """Generate fingerprint based on normalized question text."""
        norm = normalize_text(question.text)
        return f"question:{norm}"

    def check_task_duplicate(
        self,
        task: ExtractedTask,
        event_type: AttentionEventType,
        cooldown_seconds: float,
        current_time: Optional[float] = None,
    ) -> Tuple[bool, bool, str]:
        """Check if task event is a duplicate, escalated, or fresh.

        Returns:
            Tuple of (is_duplicate: bool, is_material_change: bool, fingerprint: str).
        """
        now = current_time if current_time is not None else time.time()
        fp = self.compute_task_fingerprint(task)

        if fp not in self._fingerprints:
            self._fingerprints[fp] = {
                "first_seen": now,
                "last_seen": now,
                "deadline_text": task.deadline_text,
                "status": task.status,
                "assigned_to": task.assigned_to.type,
                "hit_count": 1,
            }
            return False, False, fp

        record = self._fingerprints[fp]
        time_since_last = now - record["last_seen"]
        is_within_cooldown = time_since_last < cooldown_seconds

        # Check for material changes
        is_material_change = False

        # 1. Deadline moved earlier
        if is_deadline_tightened(record.get("deadline_text"), task.deadline_text):
            is_material_change = True

        # 2. Assignment escalated to local user
        if record.get("assigned_to") != AddresseeType.USER and task.assigned_to.type == AddresseeType.USER:
            is_material_change = True

        # 3. Status escalated to ASSIGNED or ACCEPTED
        if record.get("status") == TaskStatus.PROPOSED and task.status == TaskStatus.ASSIGNED:
            is_material_change = True

        # Update record
        record["last_seen"] = now
        record["hit_count"] += 1
        record["deadline_text"] = task.deadline_text
        record["status"] = task.status
        record["assigned_to"] = task.assigned_to.type

        if is_material_change:
            return False, True, fp

        if is_within_cooldown:
            return True, False, fp

        return False, False, fp

    def check_question_duplicate(
        self,
        question: ExtractedQuestion,
        cooldown_seconds: float,
        current_time: Optional[float] = None,
    ) -> Tuple[bool, bool, str]:
        """Check if question event is a duplicate or fresh.

        Returns:
            Tuple of (is_duplicate: bool, is_material_change: bool, fingerprint: str).
        """
        now = current_time if current_time is not None else time.time()
        fp = self.compute_question_fingerprint(question)

        if fp not in self._fingerprints:
            self._fingerprints[fp] = {
                "first_seen": now,
                "last_seen": now,
                "is_answered": question.is_answered,
                "hit_count": 1,
            }
            return False, False, fp

        record = self._fingerprints[fp]
        time_since_last = now - record["last_seen"]
        is_within_cooldown = time_since_last < cooldown_seconds

        # Material change: question status changed to answered
        is_material_change = False
        if not record.get("is_answered") and question.is_answered:
            is_material_change = True

        record["last_seen"] = now
        record["hit_count"] += 1
        record["is_answered"] = question.is_answered

        if is_material_change:
            return False, True, fp

        if is_within_cooldown:
            return True, False, fp

        return False, False, fp

    def reset(self) -> None:
        """Clear all tracked fingerprints for a new session."""
        self._fingerprints.clear()


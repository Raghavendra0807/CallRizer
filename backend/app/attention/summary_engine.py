"""Deterministic contextual action summary engine aggregating active user obligations."""

import time
from typing import List, Optional

from app.attention.models import (
    AttentionEvent,
    AttentionSummary,
    PriorityLevel,
)
from app.intelligence.models import (
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    TaskStatus,
)


class ContextualSummaryEngine:
    """Produces structured, deduplicated summaries of commitments, pending questions, and deadlines."""

    def generate_summary(
        self,
        tasks: List[ExtractedTask],
        questions: List[ExtractedQuestion],
        events: List[AttentionEvent],
    ) -> AttentionSummary:
        """Synthesize an actionable summary from current conversation intelligence state.

        Returns:
            AttentionSummary instance.
        """
        user_tasks = [
            t for t in tasks
            if t.assigned_to.type == AddresseeType.USER
            and t.status not in (TaskStatus.COMPLETED, TaskStatus.CANCELLED)
        ]

        pending_questions = [
            q for q in questions
            if q.requires_response and not q.is_answered
        ]

        # Extract deadlines
        deadlines: List[str] = []
        for t in user_tasks:
            if t.deadline_text:
                desc = f"'{t.title}': due {t.deadline_text}"
                if desc not in deadlines:
                    deadlines.append(desc)

        # Key developments from high/critical events
        key_developments: List[str] = []
        for ev in reversed(events):
            if ev.priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH):
                dev_str = f"[{ev.priority.value.upper()}] {ev.title}"
                if dev_str not in key_developments:
                    key_developments.append(dev_str)
            if len(key_developments) >= 5:
                break

        # Open action items
        open_items = [
            {
                "task_id": t.task_id,
                "title": t.title,
                "description": t.description,
                "deadline_text": t.deadline_text,
                "status": t.status.value,
                "assigned_by": t.assigned_by_name,
            }
            for t in user_tasks
        ]

        return AttentionSummary(
            generated_at=time.time(),
            direct_questions_count=len(pending_questions),
            assigned_tasks_count=len(user_tasks),
            upcoming_deadlines=deadlines,
            key_developments=key_developments,
            open_action_items=open_items,
        )


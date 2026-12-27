"""Anaphora and conversational reference resolution across rolling context."""

import re
from typing import List, Optional

from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.models import ExtractedTask, TaskStatus
from app.transcription.models import TranscriptSegment


class ReferenceResolver:
    """Resolves pronouns ('it', 'that') and follow-up statements to prior tasks, questions, or topics."""

    def __init__(self, context: RollingConversationContext) -> None:
        self.context = context

    def resolve_target_task(
        self,
        text: str,
        recent_segments: Optional[List[TranscriptSegment]] = None,
    ) -> Optional[ExtractedTask]:
        """Identify which existing task a follow-up or pronoun-containing utterance refers to.

        Args:
            text: Utterance text containing potential anaphoric reference (e.g. 'it', 'that', 'the audit').
            recent_segments: Recent segments for contextual keyword extraction.

        Returns:
            The matched ExtractedTask if evidence links to it, otherwise None.
        """
        lower = text.lower()
        tasks = self.context.get_tasks()
        if not tasks:
            return None

        # 1. Direct keyword match in utterance text
        words = re.findall(r"\b[a-zA-Z]{3,}\b", lower)
        # Exclude common stop words
        stop_words = {
            "the", "and", "that", "this", "for", "with", "from", "have", "need",
            "move", "push", "will", "can", "could", "should", "deadline", "actually",
            "please", "friday", "monday", "tuesday", "wednesday", "thursday", "today",
            "tomorrow", "yesterday", "next", "week", "take", "care", "handle",
        }
        if hasattr(self.context, "user_profile") and self.context.user_profile:
            if self.context.user_profile.preferred_name:
                stop_words.add(self.context.user_profile.preferred_name.lower())
            for alias in self.context.user_profile.aliases:
                stop_words.add(alias.lower())

        content_words = [w for w in words if w not in stop_words]

        if content_words:
            matched_task = self.context.find_matching_task(content_words)
            if matched_task:
                return matched_task

        # 2. Pronoun / Demonstrative match: 'it', 'that', 'that task', 'that thing'
        has_pronoun = bool(re.search(r"\b(it|that|that task|the task|the deadline)\b", lower))
        if has_pronoun:
            # Pick the most recently created or updated active task
            open_tasks = [
                t for t in reversed(tasks)
                if t.status in (TaskStatus.PROPOSED, TaskStatus.ASSIGNED, TaskStatus.UNCERTAIN)
            ]
            if open_tasks:
                return open_tasks[0]

        return None


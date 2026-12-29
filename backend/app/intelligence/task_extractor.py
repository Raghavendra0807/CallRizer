"""Task extraction, assignment resolution, deadline normalization, and lifecycle updates."""

from datetime import datetime, timedelta
import re
from typing import List, Optional, Tuple

from app.diarization.models import Speaker
from app.intelligence.addressee_resolver import AddresseeResolver
from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedTask,
    TaskStatus,
)
from app.intelligence.reference_resolver import ReferenceResolver
from app.transcription.models import TranscriptSegment


def normalize_deadline_phrase(phrase: str) -> Optional[str]:
    """Normalize colloquial temporal phrases (e.g. 'by Friday', 'tomorrow at 5 PM') to ISO-like strings."""
    if not phrase:
        return None

    lower = phrase.lower().strip()
    now = datetime.now()
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

    # Check for weekday name
    for idx, day in enumerate(days):
        if day in lower:
            current_day = now.weekday()
            days_ahead = (idx - current_day) % 7
            if days_ahead == 0:
                days_ahead = 7  # Next week's occurrence
            target_date = now + timedelta(days=days_ahead)
            return target_date.strftime("%Y-%m-%d (") + day.capitalize() + ")"

    if "tomorrow" in lower:
        target_date = now + timedelta(days=1)
        return target_date.strftime("%Y-%m-%d (Tomorrow)")
    if "today" in lower or "eod" in lower or "end of day" in lower:
        return now.strftime("%Y-%m-%d (End of Day)")
    if "next week" in lower:
        target_date = now + timedelta(days=7)
        return target_date.strftime("%Y-%m-%d (Next Week)")

    return phrase


class TaskExtractor:
    """Extracts actionable tasks, tracks status changes, and manages deadline updates."""

    def __init__(
        self,
        context: RollingConversationContext,
        addressee_resolver: Optional[AddresseeResolver] = None,
        reference_resolver: Optional[ReferenceResolver] = None,
    ) -> None:
        self.context = context
        self.addressee_resolver = addressee_resolver or AddresseeResolver(context.user_profile)
        self.reference_resolver = reference_resolver or ReferenceResolver(context)

        # Actionable intent indicators
        self._action_patterns = [
            r"\b(need(s)? to|have to|must|should|please|can you|could you)\s+([a-zA-Z\s]{4,35})\b",
            r"\b(handle|finish|complete|implement|fix|prepare|create|review|send|test)\s+([a-zA-Z\s]{3,30})\b",
        ]

        # Temporal deadline regex
        self._deadline_regex = re.compile(
            r"\b(by|before|until|due( by)?|to|deadline is)\s+([a-zA-Z0-9\s:]{0,20}\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|today|end of day|eod|next week|\d{1,2}(:\d{2})?\s*(am|pm)))\b",
            re.IGNORECASE,
        )

        # Acceptance & Rejection patterns
        self._accept_patterns = [
            r"\b(i\'ll (handle|take care of|do|finish)|sure, i\'ll|i can do that|happy to handle|i\'m on it|will do|got it,?\s*i\'ll|sure thing,?\s*i\'ll)\b",
        ]
        self._decline_patterns = [
            r"\b(i can\'t (do|handle|take)|won\'t be able to|unable to handle|decline)\b",
        ]

    def extract_from_segment(
        self,
        segment: TranscriptSegment,
        active_speakers: List[Speaker],
        recent_segments: Optional[List[TranscriptSegment]] = None,
    ) -> Tuple[Optional[ExtractedTask], bool]:
        """Inspect a transcript segment to extract a new task or update an existing one.

        Args:
            segment: Finalized transcript segment.
            active_speakers: List of active speakers for identity resolution.
            recent_segments: Recent history for context.

        Returns:
            Tuple of (ExtractedTask or None, is_new_task: bool).
        """
        text = segment.text.strip()
        lower = text.lower()
        spk_id = segment.speaker_id or "unknown"
        spk_name = segment.speaker_display_name or ("You" if spk_id == "user" else "Participant")

        # 1. Check for Deadline Update or Extension for an existing task
        if re.search(r"\b(move\s+(.*)?deadline|push\s+(.*)?deadline|change\s+(.*)?deadline|reschedule\s+(.*)?to|push\s+(it|that)\s+to|deadline\s+(for\s+.*)?is)\b", lower):
            target_task = self.reference_resolver.resolve_target_task(text, recent_segments)
            if target_task:
                deadline_match = self._deadline_regex.search(text)
                raw_deadline = deadline_match.group(0) if deadline_match else text
                new_deadline = re.sub(r"^(?:to|by|before|until|due(?:\s+by)?|deadline\s+is)\s+", "", raw_deadline, flags=re.IGNORECASE).strip()
                target_task.deadline_text = new_deadline
                target_task.normalized_deadline = normalize_deadline_phrase(new_deadline)
                if segment.id not in target_task.evidence_segment_ids:
                    target_task.evidence_segment_ids.append(segment.id)
                self.context.register_task(target_task)
                return target_task, False

        # 2. Check for Task Acceptance / Commitment matching an existing task
        for pat in self._accept_patterns:
            if re.search(pat, lower):
                target_task = self.reference_resolver.resolve_target_task(text, recent_segments)
                if target_task:
                    target_task.status = TaskStatus.ACCEPTED
                    # Update assignee to the speaker making the commitment
                    target_task.assigned_to = Addressee(
                        type=AddresseeType.USER if spk_id == "user" else AddresseeType.SPECIFIC_SPEAKER,
                        speaker_id=spk_id,
                        display_name=spk_name,
                        confidence=0.95,
                        evidence_text=text,
                    )
                    if segment.id not in target_task.evidence_segment_ids:
                        target_task.evidence_segment_ids.append(segment.id)
                    self.context.register_task(target_task)
                    return target_task, False

        # 3. Check for Task Decline / Rejection
        for pat in self._decline_patterns:
            if re.search(pat, lower):
                target_task = self.reference_resolver.resolve_target_task(text, recent_segments)
                if target_task:
                    target_task.status = TaskStatus.DECLINED
                    if segment.id not in target_task.evidence_segment_ids:
                        target_task.evidence_segment_ids.append(segment.id)
                    self.context.register_task(target_task)
                    return target_task, False

        # 4. Check for Ambiguous statement ("Someone should probably check that thing")
        if re.search(r"\b(someone should probably|check that thing|somebody ought to|might want to check)\b", lower):
            task = ExtractedTask(
                title="Unresolved action item",
                description=text,
                assigned_to=Addressee(
                    type=AddresseeType.UNKNOWN,
                    display_name="Unspecified",
                    confidence=0.35,
                    evidence_text=text,
                ),
                assigned_by=spk_id,
                assigned_by_name=spk_name,
                status=TaskStatus.UNCERTAIN,
                confidence=0.35,
                evidence_segment_ids=[segment.id],
            )
            self.context.register_task(task)
            return task, True

        # 5. Check for Actionable Directives or Commitments
        # Must contain an actionable verb phrase or commitment
        is_commitment = bool(re.search(r"\b(i\'ll|i will|i am going to|i can handle)\b", lower))
        has_directive = any(re.search(pat, lower) for pat in self._action_patterns)

        if not (is_commitment or has_directive):
            return None, False

        # Filter out purely general discussion or hypothetical thoughts
        if re.search(r"\b(if we ever|hypothetically|in theory|wonder if)\b", lower):
            return None, False

        # If it's an informational question inquiring about status or progress, do not treat as a task
        if "?" in text and re.search(r"\b(check (the )?.*status|how is|what is|where is|status of|did you|have you)\b", lower):
            return None, False

        # Extract deadline if mentioned
        deadline_match = self._deadline_regex.search(text)
        raw_deadline = deadline_match.group(0) if deadline_match else None
        deadline_text = (
            re.sub(r"^(?:to|by|before|until|due(?:\s+by)?|deadline\s+is)\s+", "", raw_deadline, flags=re.IGNORECASE).strip()
            if raw_deadline
            else None
        )
        normalized_deadline = normalize_deadline_phrase(deadline_text) if deadline_text else None

        # Resolve Addressee
        if is_commitment:
            # Self-assignment
            assigned_to = Addressee(
                type=AddresseeType.USER if spk_id == "user" else AddresseeType.SPECIFIC_SPEAKER,
                speaker_id=spk_id,
                display_name=spk_name,
                confidence=0.95,
                evidence_text="Self commitment",
            )
            task_status = TaskStatus.ACCEPTED
            confidence = 0.92
        else:
            assigned_to = self.addressee_resolver.resolve_addressee(
                text=text,
                speaking_speaker_id=spk_id,
                active_speakers=active_speakers,
                recent_segments=recent_segments,
            )
            if assigned_to.type in (AddresseeType.USER, AddresseeType.SPECIFIC_SPEAKER):
                task_status = TaskStatus.ASSIGNED
                confidence = 0.90 if assigned_to.type == AddresseeType.USER else 0.85
            elif assigned_to.type == AddresseeType.GROUP:
                task_status = TaskStatus.PROPOSED
                confidence = 0.82
            else:
                task_status = TaskStatus.UNCERTAIN
                confidence = 0.50

        # Construct concise title from cleaned text
        clean_title = re.sub(
            r"^(hey\s+[a-zA-Z]+[,\s]+|[a-zA-Z]+[,\s]+(?:please\s+|can you\s+|could you\s+|would you\s+)?|please\s+|we need to\s+|i\'ll\s+|i will\s+|i am going to\s+)",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        clean_title = re.sub(r"[.!?]+$", "", clean_title).strip()
        if len(clean_title) > 76:
            clean_title = clean_title[:73].rsplit(" ", 1)[0] + "..."
        clean_title = clean_title[0].upper() + clean_title[1:] if clean_title else "Action item"

        # Check for duplicate prevention
        existing = self.reference_resolver.resolve_target_task(text, recent_segments)
        if existing and existing.status in (TaskStatus.PROPOSED, TaskStatus.ASSIGNED):
            if deadline_text and not existing.deadline_text:
                existing.deadline_text = deadline_text
                existing.normalized_deadline = normalized_deadline
                if segment.id not in existing.evidence_segment_ids:
                    existing.evidence_segment_ids.append(segment.id)
                self.context.register_task(existing)
                return existing, False

        task = ExtractedTask(
            title=clean_title,
            description=text,
            assigned_to=assigned_to,
            assigned_by=spk_id,
            assigned_by_name=spk_name,
            deadline_text=deadline_text,
            normalized_deadline=normalized_deadline,
            status=task_status,
            confidence=confidence,
            evidence_segment_ids=[segment.id],
        )

        self.context.register_task(task)
        return task, True

"""Coordinates attention scoring, priority classification, deduplication, cooldowns, and policies."""

import asyncio
from collections import deque
import logging
import threading
import time
from typing import Deque, Dict, List, Optional

from app.attention.cooldown_manager import CooldownManager
from app.attention.deduplication import DeduplicationTracker, is_deadline_tightened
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
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    QuestionType,
    TaskStatus,
)
from app.services.connection_manager import manager
from app.transcription.models import TranscriptSegment

logger = logging.getLogger(__name__)


class AttentionManager:
    """Central attention engine evaluating conversation developments, managing user notifications, and enforcing cooldowns."""

    def __init__(self, preferences: Optional[AttentionPreferences] = None) -> None:
        self._lock = threading.RLock()
        self.preferences = preferences or AttentionPreferences()

        # Engine subcomponents
        self.scoring_engine = AttentionScoringEngine(self.preferences)
        self.priority_classifier = PriorityClassifier(self.preferences)
        self.policy_engine = NotificationPolicyEngine(self.preferences)
        self.deduplication = DeduplicationTracker()
        self.cooldown = CooldownManager(default_cooldown_seconds=float(self.preferences.cooldown_seconds))
        self.summary_engine = ContextualSummaryEngine()

        # Bounded session storage
        self._events: Deque[AttentionEvent] = deque(maxlen=150)
        self._events_by_id: Dict[str, AttentionEvent] = {}
        self._events_by_source_id: Dict[str, AttentionEvent] = {}
        self._fingerprint_to_event_id: Dict[str, str] = {}

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._active = True

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Register the active asyncio event loop for threadsafe WebSocket broadcasting."""
        self._loop = loop

    def _broadcast_threadsafe(self, message: dict) -> None:
        """Schedule an attention broadcast on the FastAPI asyncio event loop."""
        if self._loop and self._loop.is_running() and manager.connection_count > 0:
            try:
                asyncio.run_coroutine_threadsafe(manager.broadcast(message), self._loop)
            except Exception as exc:
                logger.debug("Failed to dispatch attention broadcast: %s", exc)

    def process_task_event(
        self,
        task: ExtractedTask,
        event_type: AttentionEventType = AttentionEventType.TASK_ASSIGNED,
        is_deadline_change: bool = False,
        is_earlier_deadline: bool = False,
        current_time: Optional[float] = None,
        segment: Optional[TranscriptSegment] = None,
        context_snippet: Optional[str] = None,
    ) -> AttentionEvent:
        """Evaluate an extracted task for user attention, deduplication, and notification.

        Returns:
            AttentionEvent instance.
        """
        with self._lock:
            now = current_time if current_time is not None else time.time()

            # 1. Deduplication and material escalation check
            is_dup, is_mat, fp = self.deduplication.check_task_duplicate(
                task=task,
                event_type=event_type,
                cooldown_seconds=float(self.preferences.cooldown_seconds),
                current_time=now,
            )

            # Check if this task event was explicitly flagged as deadline change or earlier
            if is_deadline_change:
                event_type = AttentionEventType.DEADLINE_CHANGE
            elif task.status == TaskStatus.ACCEPTED:
                event_type = AttentionEventType.TASK_ACCEPTED
            elif task.status == TaskStatus.DECLINED:
                event_type = AttentionEventType.TASK_DECLINED

            is_on_cd = self.cooldown.is_on_cooldown(
                fp,
                cooldown_seconds=float(self.preferences.cooldown_seconds),
                current_time=now,
            )

            # 2. Score the event
            score, reasoning = self.scoring_engine.score_task_event(
                task=task,
                event_type=event_type,
                is_earlier_deadline=(is_earlier_deadline or is_mat),
                is_acknowledged=False,
            )

            # 3. Classify Priority
            priority, requires_attention = self.priority_classifier.classify_priority(
                score=score,
                event_type=event_type,
                task=task,
            )

            # 4. Evaluate Notification Policy
            is_cooldown_suppressed = (is_dup and not is_mat and is_on_cd)
            recommendation = self.policy_engine.evaluate_policy(
                priority=priority,
                event_type=event_type,
                requires_attention=requires_attention,
                is_cooldown_suppressed=is_cooldown_suppressed,
                task=task,
            )

            # 5. Determine Notification Status
            if recommendation == NotificationRecommendation.SUPPRESS:
                status = NotificationStatus.SUPPRESSED
            elif recommendation in (NotificationRecommendation.IMMEDIATE, NotificationRecommendation.DELAYED):
                status = NotificationStatus.RECOMMENDED
                self.cooldown.record_alert(fp, current_time=now)
            elif recommendation == NotificationRecommendation.DIGEST:
                status = NotificationStatus.DIGESTED
            else:
                status = NotificationStatus.RECOMMENDED

            # 6. Build Title and Contextual Description
            if event_type == AttentionEventType.DEADLINE_CHANGE:
                title = f"Deadline Changed: {task.title}"
                desc = f"Deadline updated to '{task.deadline_text or 'unspecified'}' by {task.assigned_by_name}."
            elif task.assigned_to.type == AddresseeType.USER:
                title = f"Task Assigned to You: {task.title}"
                desc = f"{task.assigned_by_name} assigned '{task.title}' to you."
                if task.deadline_text:
                    desc += f" Due: {task.deadline_text}."
            elif task.assigned_to.type == AddresseeType.GROUP:
                title = f"Team Task: {task.title}"
                desc = f"Group responsibility noted: {task.description}."
            else:
                title = f"Task: {task.title}"
                desc = f"Assigned to {task.assigned_to.display_name} by {task.assigned_by_name}."

            event = AttentionEvent(
                source_event_id=task.task_id,
                event_type=event_type,
                title=title,
                description=desc,
                priority=priority,
                score=score,
                requires_attention=requires_attention,
                notification_recommendation=recommendation,
                notification_reason=reasoning,
                score_breakdown=[part.strip() for part in reasoning.split(";") if part.strip()],
                context_snippet=context_snippet,
                spoken_text=segment.text if segment else None,
                speaker_id=(segment.speaker_id or "unknown") if segment else task.assigned_by,
                speaker_name=(segment.speaker_display_name or "Participant") if segment else task.assigned_by_name,
                addressee=task.assigned_to,
                task_id=task.task_id,
                evidence_segment_ids=task.evidence_segment_ids,
                created_at=now,
                updated_at=now,
                notification_status=status,
            )

            # Register event in history
            self._events.append(event)
            self._events_by_id[event.attention_event_id] = event
            self._events_by_source_id[task.task_id] = event
            self._fingerprint_to_event_id[fp] = event.attention_event_id

        # Broadcast over WebSocket
        self._broadcast_threadsafe({
            "type": "attention_event" if not is_mat else "attention_event_updated",
            "payload": event.model_dump(),
        })

        return event

    def process_question_event(
        self,
        question: ExtractedQuestion,
        current_time: Optional[float] = None,
        context_snippet: Optional[str] = None,
    ) -> AttentionEvent:
        """Evaluate an extracted question for user attention, answer status, and notification.

        Returns:
            AttentionEvent instance.
        """
        with self._lock:
            now = current_time if current_time is not None else time.time()

            # 1. Deduplication and material change check
            is_dup, is_mat, fp = self.deduplication.check_question_duplicate(
                question=question,
                cooldown_seconds=float(self.preferences.cooldown_seconds),
                current_time=now,
            )

            is_on_cd = self.cooldown.is_on_cooldown(
                fp,
                cooldown_seconds=float(self.preferences.cooldown_seconds),
                current_time=now,
            )

            # 2. Score Question
            score, reasoning = self.scoring_engine.score_question_event(
                question=question,
                is_acknowledged=False,
            )

            # 3. Classify Priority
            priority, requires_attention = self.priority_classifier.classify_priority(
                score=score,
                event_type=AttentionEventType.DIRECT_QUESTION,
                question=question,
            )

            # 4. Evaluate Policy
            is_cooldown_suppressed = (is_dup and not is_mat and is_on_cd)
            recommendation = self.policy_engine.evaluate_policy(
                priority=priority,
                event_type=AttentionEventType.DIRECT_QUESTION,
                requires_attention=requires_attention,
                is_cooldown_suppressed=is_cooldown_suppressed,
                question=question,
            )

            # 5. Determine Notification Status
            if recommendation == NotificationRecommendation.SUPPRESS:
                status = NotificationStatus.SUPPRESSED
            elif question.is_answered:
                status = NotificationStatus.DISMISSED
            elif recommendation in (NotificationRecommendation.IMMEDIATE, NotificationRecommendation.DELAYED):
                status = NotificationStatus.RECOMMENDED
                self.cooldown.record_alert(fp, current_time=now)
            elif recommendation == NotificationRecommendation.DIGEST:
                status = NotificationStatus.DIGESTED
            else:
                status = NotificationStatus.RECOMMENDED

            # 6. Title and Description
            if question.question_type == QuestionType.DIRECT_TO_USER:
                title = f"Question for You from {question.speaker_name}"
            elif question.question_type == QuestionType.GROUP:
                title = f"Group Question from {question.speaker_name}"
            else:
                title = f"Question from {question.speaker_name}"

            desc = f'"{question.text}"'
            if question.is_answered and question.answer_text:
                desc += f" (Answered: {question.answer_text})"

            # If this question was previously registered and now answered, update the existing event
            existing_event_id = self._fingerprint_to_event_id.get(fp)
            if existing_event_id and existing_event_id in self._events_by_id and question.is_answered:
                existing = self._events_by_id[existing_event_id]
                existing.score = score
                existing.priority = priority
                existing.requires_attention = False
                existing.notification_recommendation = recommendation
                existing.notification_reason = reasoning
                existing.score_breakdown = [part.strip() for part in reasoning.split(";") if part.strip()]
                existing.notification_status = NotificationStatus.DISMISSED
                existing.description = desc
                existing.updated_at = now

                self._broadcast_threadsafe({
                    "type": "attention_event_updated",
                    "payload": existing.model_dump(),
                })
                return existing

            event = AttentionEvent(
                source_event_id=question.question_id,
                event_type=AttentionEventType.DIRECT_QUESTION if question.question_type == QuestionType.DIRECT_TO_USER else AttentionEventType.UNANSWERED_QUESTION,
                title=title,
                description=desc,
                priority=priority,
                score=score,
                requires_attention=requires_attention,
                notification_recommendation=recommendation,
                notification_reason=reasoning,
                score_breakdown=[part.strip() for part in reasoning.split(";") if part.strip()],
                context_snippet=context_snippet,
                speaker_id=question.speaker_id,
                speaker_name=question.speaker_name,
                addressee=question.addressee,
                spoken_text=question.text,
                question_id=question.question_id,
                evidence_segment_ids=question.evidence_segment_ids,
                created_at=now,
                updated_at=now,
                notification_status=status,
            )

            self._events.append(event)
            self._events_by_id[event.attention_event_id] = event
            self._events_by_source_id[question.question_id] = event
            self._fingerprint_to_event_id[fp] = event.attention_event_id

        self._broadcast_threadsafe({
            "type": "attention_event",
            "payload": event.model_dump(),
        })

        return event

    def process_direct_address(
        self,
        segment: TranscriptSegment,
        addressee: Addressee,
        context_snippet: Optional[str] = None,
    ) -> AttentionEvent:
        """Surface a named turn even when it contains neither a task nor a question."""
        with self._lock:
            fp = f"address:{segment.speaker_id}:{segment.text.strip().casefold()}"
            priority, requires_attention = self.priority_classifier.classify_priority(80, AttentionEventType.DIRECT_ADDRESS)
            recommendation = self.policy_engine.evaluate_policy(
                priority, AttentionEventType.DIRECT_ADDRESS, requires_attention,
                is_cooldown_suppressed=self.cooldown.is_on_cooldown(fp),
            )
            status = NotificationStatus.RECOMMENDED
            if recommendation == NotificationRecommendation.SUPPRESS:
                status = NotificationStatus.SUPPRESSED
            elif recommendation == NotificationRecommendation.DIGEST:
                status = NotificationStatus.DIGESTED
            elif recommendation in (NotificationRecommendation.IMMEDIATE, NotificationRecommendation.DELAYED):
                self.cooldown.record_alert(fp)
            name = segment.speaker_display_name or "Participant"
            reason = f"Direct name callout detected ({addressee.evidence_text or 'name'}) (+80)"
            event = AttentionEvent(
                source_event_id=segment.id, event_type=AttentionEventType.DIRECT_ADDRESS,
                title=f"{name} is speaking to you", description=segment.text, spoken_text=segment.text,
                context_snippet=context_snippet,
                score_breakdown=[reason],
                priority=priority, score=80, requires_attention=requires_attention,
                notification_recommendation=recommendation, notification_status=status,
                notification_reason=reason,
                speaker_id=segment.speaker_id or "unknown", speaker_name=name,
                addressee=addressee, evidence_segment_ids=[segment.id],
            )
            self._events.append(event)
            self._events_by_id[event.attention_event_id] = event
            self._events_by_source_id[segment.id] = event
            self._fingerprint_to_event_id[fp] = event.attention_event_id
        self._broadcast_threadsafe({"type": "attention_event", "payload": event.model_dump()})
        return event

    def process_keyword_match(
        self,
        segment: TranscriptSegment,
        keyword: str,
        context_snippet: Optional[str] = None,
    ) -> AttentionEvent:
        """Surface a watchlist keyword match from remote call audio."""
        with self._lock:
            fp = f"keyword:{keyword.casefold()}"
            is_cd = self.cooldown.is_on_cooldown(fp)
            priority, requires_attention = self.priority_classifier.classify_priority(72, AttentionEventType.KEYWORD_MATCH)
            recommendation = self.policy_engine.evaluate_policy(
                priority, AttentionEventType.KEYWORD_MATCH, requires_attention,
                is_cooldown_suppressed=is_cd,
            )
            status = NotificationStatus.RECOMMENDED
            if recommendation == NotificationRecommendation.SUPPRESS:
                status = NotificationStatus.SUPPRESSED
            elif recommendation == NotificationRecommendation.DIGEST:
                status = NotificationStatus.DIGESTED
            elif recommendation in (NotificationRecommendation.IMMEDIATE, NotificationRecommendation.DELAYED):
                self.cooldown.record_alert(fp)
            name = segment.speaker_display_name or "Participant"
            reason = f"Watchlist keyword '{keyword}' mentioned (+72)"
            event = AttentionEvent(
                source_event_id=segment.id,
                event_type=AttentionEventType.KEYWORD_MATCH,
                title=f"Keyword '{keyword}' heard",
                description=segment.text,
                spoken_text=segment.text,
                context_snippet=context_snippet,
                matched_keyword=keyword,
                score_breakdown=[reason],
                priority=priority,
                score=72,
                requires_attention=requires_attention,
                notification_recommendation=recommendation,
                notification_status=status,
                notification_reason=reason,
                speaker_id=segment.speaker_id or "unknown",
                speaker_name=name,
                addressee=Addressee(
                    type=AddresseeType.GROUP,
                    display_name="Watchlist",
                    confidence=0.95,
                    evidence_text=keyword,
                ),
                evidence_segment_ids=[segment.id],
            )
            self._events.append(event)
            self._events_by_id[event.attention_event_id] = event
            self._events_by_source_id[segment.id] = event
            self._fingerprint_to_event_id[fp] = event.attention_event_id
        self._broadcast_threadsafe({"type": "attention_event", "payload": event.model_dump()})
        return event

    def record_feedback(
        self,
        attention_event_id: str,
        feedback: str,
        current_time: Optional[float] = None,
    ) -> Optional[AttentionEvent]:
        """Record user quality feedback ('helpful' or 'false_positive') on an alert."""
        with self._lock:
            event = self._events_by_id.get(attention_event_id)
            if not event:
                return None
            now = current_time if current_time is not None else time.time()
            event.feedback = feedback
            event.updated_at = now
            if feedback == "false_positive":
                event.notification_status = NotificationStatus.DISMISSED
                event.requires_attention = False
                for fp, ev_id in self._fingerprint_to_event_id.items():
                    if ev_id == attention_event_id:
                        self.cooldown.dismiss_key(fp, current_time=now)
                        break
        self._broadcast_threadsafe({"type": "attention_event_updated", "payload": event.model_dump()})
        return event

    def snooze_event(
        self,
        attention_event_id: str,
        minutes: int = 5,
        current_time: Optional[float] = None,
    ) -> Optional[AttentionEvent]:
        """Snooze an alert for the specified number of minutes."""
        with self._lock:
            event = self._events_by_id.get(attention_event_id)
            if not event:
                return None
            now = current_time if current_time is not None else time.time()
            event.snoozed_until = now + (max(1, min(60, minutes)) * 60.0)
            event.updated_at = now
        self._broadcast_threadsafe({"type": "attention_event_updated", "payload": event.model_dump()})
        return event

    def acknowledge_all(self, current_time: Optional[float] = None) -> int:
        """Acknowledge all currently pending attention events."""
        updated: List[AttentionEvent] = []
        with self._lock:
            now = current_time if current_time is not None else time.time()
            for ev in self._events:
                if ev.requires_attention and not ev.acknowledged and ev.notification_status != NotificationStatus.DISMISSED:
                    ev.acknowledged = True
                    ev.snoozed_until = None
                    ev.notification_status = NotificationStatus.ACKNOWLEDGED
                    ev.updated_at = now
                    updated.append(ev)
        for ev in updated:
            self._broadcast_threadsafe({"type": "attention_event_acknowledged", "payload": ev.model_dump()})
        if updated:
            self._broadcast_threadsafe({"type": "attention_status", "payload": self.get_status().model_dump()})
        return len(updated)

    def get_quality_metrics(self) -> Dict[str, object]:
        """Return pilot quality metrics for monitoring false alerts and response rate."""
        with self._lock:
            events = list(self._events)
            surfaced = [e for e in events if e.notification_recommendation in (NotificationRecommendation.IMMEDIATE, NotificationRecommendation.DELAYED)]
            helpful = sum(1 for e in events if e.feedback == "helpful")
            false_positives = sum(1 for e in events if e.feedback == "false_positive")
            snoozed = sum(1 for e in events if e.snoozed_until and e.snoozed_until > time.time() and not e.acknowledged)
            avg_score = round(sum(e.score for e in surfaced) / len(surfaced), 1) if surfaced else 0.0
            fp_rate = round((false_positives / len(surfaced)) * 100.0, 1) if surfaced else 0.0
            return {
                "total_evaluated": len(events),
                "total_surfaced": len(surfaced),
                "acknowledged": sum(1 for e in events if e.acknowledged),
                "dismissed": sum(1 for e in events if e.notification_status == NotificationStatus.DISMISSED),
                "snoozed": snoozed,
                "helpful_feedback": helpful,
                "false_positives": false_positives,
                "false_positive_rate_pct": fp_rate,
                "avg_alert_score": avg_score,
            }

    def acknowledge_event(self, attention_event_id: str, current_time: Optional[float] = None) -> Optional[AttentionEvent]:
        """Acknowledge an attention event, suppressing repeated duplicate alerts while allowing material changes."""
        with self._lock:
            event = self._events_by_id.get(attention_event_id)
            if not event:
                return None

            now = current_time if current_time is not None else time.time()
            event.acknowledged = True
            event.notification_status = NotificationStatus.ACKNOWLEDGED
            event.updated_at = now

            # Find matching fingerprint and register in cooldown
            for fp, ev_id in self._fingerprint_to_event_id.items():
                if ev_id == attention_event_id:
                    self.cooldown.acknowledge_key(fp, current_time=now)
                    break

        self._broadcast_threadsafe({
            "type": "attention_event_acknowledged",
            "payload": event.model_dump(),
        })
        return event

    def dismiss_event(self, attention_event_id: str, current_time: Optional[float] = None) -> Optional[AttentionEvent]:
        """Dismiss an attention event."""
        with self._lock:
            event = self._events_by_id.get(attention_event_id)
            if not event:
                return None

            now = current_time if current_time is not None else time.time()
            event.notification_status = NotificationStatus.DISMISSED
            event.updated_at = now

            for fp, ev_id in self._fingerprint_to_event_id.items():
                if ev_id == attention_event_id:
                    self.cooldown.dismiss_key(fp, current_time=now)
                    break

        self._broadcast_threadsafe({
            "type": "attention_event_updated",
            "payload": event.model_dump(),
        })
        return event

    def record_notification_delivered(
        self,
        event_id: str,
        native_id: Optional[int] = None,
        current_time: Optional[float] = None,
    ) -> Optional[AttentionEvent]:
        """Mark that a native desktop notification was successfully delivered to the user."""
        with self._lock:
            event = self._events_by_id.get(event_id)
            if not event:
                return None

            now = current_time if current_time is not None else time.time()
            event.delivery_attempted_at = event.delivery_attempted_at or now
            event.delivered_at = event.delivered_at or now
            event.delivery_error = None
            if native_id is not None:
                event.native_notification_id = native_id

            # Only transition to NOTIFIED if not already ACKNOWLEDGED or DISMISSED
            if event.notification_status not in (NotificationStatus.ACKNOWLEDGED, NotificationStatus.DISMISSED):
                event.notification_status = NotificationStatus.NOTIFIED
            event.updated_at = now

        self._broadcast_threadsafe({
            "type": "attention_event_delivered",
            "payload": event.model_dump(),
        })
        return event

    def record_notification_failed(
        self,
        event_id: str,
        error: str,
        current_time: Optional[float] = None,
    ) -> Optional[AttentionEvent]:
        """Record that native desktop notification delivery failed."""
        with self._lock:
            event = self._events_by_id.get(event_id)
            if not event:
                return None

            now = current_time if current_time is not None else time.time()
            event.delivery_attempted_at = now
            event.delivery_error = error
            if event.notification_status not in (NotificationStatus.ACKNOWLEDGED, NotificationStatus.DISMISSED):
                event.notification_status = NotificationStatus.FAILED
            event.updated_at = now

        self._broadcast_threadsafe({
            "type": "attention_event_failed",
            "payload": event.model_dump(),
        })
        return event

    def get_notification_status(self) -> NotificationStatusResponse:
        """Return operational telemetry on native notification deliveries."""
        with self._lock:
            events = list(self._events)
            delivered = sum(
                1 for e in events
                if e.delivered_at is not None or e.notification_status == NotificationStatus.NOTIFIED
            )
            failed = sum(
                1 for e in events
                if e.notification_status == NotificationStatus.FAILED or e.delivery_error is not None
            )
            pending = sum(
                1 for e in events
                if e.notification_recommendation == NotificationRecommendation.IMMEDIATE
                and e.delivered_at is None
                and e.notification_status not in (
                    NotificationStatus.ACKNOWLEDGED,
                    NotificationStatus.DISMISSED,
                    NotificationStatus.SUPPRESSED,
                    NotificationStatus.FAILED,
                )
            )

            return NotificationStatusResponse(
                active=self._active,
                native_notifications_enabled=self.preferences.enable_native_notifications,
                quiet_mode=self.preferences.quiet_mode,
                total_delivered=delivered,
                total_failed=failed,
                pending_delivery=pending,
            )

    def update_preferences(self, preferences: AttentionPreferences) -> AttentionPreferences:
        """Update configurable alert thresholds and toggles."""
        with self._lock:
            self.preferences = preferences
            self.scoring_engine.preferences = preferences
            self.priority_classifier.preferences = preferences
            self.policy_engine.preferences = preferences
            self.cooldown.default_cooldown_seconds = float(preferences.cooldown_seconds)

        self._broadcast_threadsafe({
            "type": "attention_preferences_updated",
            "payload": self.preferences.model_dump(),
        })
        return self.preferences

    def get_events(
        self,
        limit: int = 50,
        priority: Optional[PriorityLevel] = None,
    ) -> List[AttentionEvent]:
        """Return historical attention events, optionally filtered by priority."""
        with self._lock:
            events = list(self._events)
            if priority:
                events = [e for e in events if e.priority == priority]
            return list(reversed(events))[:limit]

    def get_event_by_id(self, event_id: str) -> Optional[AttentionEvent]:
        """Retrieve a specific attention event by its unique ID."""
        with self._lock:
            return self._events_by_id.get(event_id)

    def get_status(self) -> AttentionStatusResponse:
        """Return engine operational status and aggregate metrics."""
        with self._lock:
            events = list(self._events)
            crit = sum(1 for e in events if e.priority == PriorityLevel.CRITICAL)
            high = sum(1 for e in events if e.priority == PriorityLevel.HIGH)
            med = sum(1 for e in events if e.priority == PriorityLevel.MEDIUM)
            low = sum(1 for e in events if e.priority == PriorityLevel.LOW)
            ack = sum(1 for e in events if e.acknowledged)
            pending = sum(
                1 for e in events
                if e.requires_attention and not e.acknowledged and e.notification_status != NotificationStatus.DISMISSED
            )

            return AttentionStatusResponse(
                active=self._active,
                total_events=len(events),
                critical_events=crit,
                high_events=high,
                medium_events=med,
                low_events=low,
                pending_notifications=pending,
                acknowledged_events=ack,
                preferences=self.preferences,
            )

    def get_summary(
        self,
        tasks: Optional[List[ExtractedTask]] = None,
        questions: Optional[List[ExtractedQuestion]] = None,
    ) -> AttentionSummary:
        """Generate structured contextual summary from active state."""
        with self._lock:
            return self.summary_engine.generate_summary(
                tasks=tasks or [],
                questions=questions or [],
                events=list(self._events),
            )

    def reset(self) -> None:
        """Clear all session attention history and cooldown tracking."""
        with self._lock:
            self._events.clear()
            self._events_by_id.clear()
            self._events_by_source_id.clear()
            self._fingerprint_to_event_id.clear()
            self.deduplication.reset()
            self.cooldown.reset()

        self._broadcast_threadsafe({
            "type": "attention_status",
            "payload": self.get_status().model_dump(),
        })


# Global singleton instance
attention_manager = AttentionManager()

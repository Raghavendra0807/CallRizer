"""Central coordinator for conversation intelligence, context tracking, and real-time event broadcasting."""

import asyncio
import logging
import threading
import time
from functools import partial
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from app.diarization.speaker_manager import SpeakerManager
from app.intelligence.addressee_resolver import AddresseeResolver
from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.intent_classifier import IntentClassifier
from app.intelligence.models import (
    AddresseeType,
    ConversationTopic,
    ExtractedQuestion,
    ExtractedTask,
    IntelligenceStatusResponse,
    IntentCategory,
    IntentClassification,
    TaskStatus,
    UserProfileConfig,
)
from app.intelligence.question_analyzer import QuestionAnalyzer
from app.intelligence.reference_resolver import ReferenceResolver
from app.intelligence.task_extractor import TaskExtractor
from app.services.connection_manager import manager
from app.transcription.models import TranscriptSegment

if TYPE_CHECKING:
    from app.transcription.reply_monitor import ReplyMonitor

logger = logging.getLogger(__name__)


class IntelligenceManager:
    """Orchestrates intent classification, question understanding, and task extraction across conversations."""

    def __init__(
        self,
        speaker_manager: Optional[SpeakerManager] = None,
        user_profile: Optional[UserProfileConfig] = None,
    ) -> None:
        self._lock = threading.RLock()
        self.user_profile = user_profile or UserProfileConfig()
        self.context = RollingConversationContext(user_profile=self.user_profile)
        self.speaker_manager = speaker_manager
        
        self.addressee_resolver = AddresseeResolver(user_profile=self.user_profile)
        self.intent_classifier = IntentClassifier(addressee_resolver=self.addressee_resolver)
        self.reference_resolver = ReferenceResolver(context=self.context)
        self.question_analyzer = QuestionAnalyzer(
            context=self.context,
            addressee_resolver=self.addressee_resolver,
        )
        self.task_extractor = TaskExtractor(
            context=self.context,
            addressee_resolver=self.addressee_resolver,
            reference_resolver=self.reference_resolver,
        )

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._active = True
        self.attention_manager = None

    def set_attention_manager(self, attention_manager) -> None:
        """Link the AttentionManager for Phase 5 attention evaluation."""
        self.attention_manager = attention_manager

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Register the active asyncio event loop for threadsafe WebSocket broadcasting."""
        self._loop = loop

    def set_speaker_manager(self, speaker_manager: SpeakerManager) -> None:
        """Link the session SpeakerManager from Phase 3."""
        self.speaker_manager = speaker_manager

    def _broadcast_threadsafe(self, message: dict) -> None:
        """Schedule a message broadcast on the FastAPI asyncio event loop."""
        if self._loop and self._loop.is_running() and manager.connection_count > 0:
            try:
                asyncio.run_coroutine_threadsafe(manager.broadcast(message), self._loop)
            except Exception as exc:
                logger.debug("Failed to dispatch intelligence broadcast: %s", exc)

    def reset(self) -> None:
        """Reset all conversation context and intelligence registries for a fresh session."""
        with self._lock:
            self.context.reset()
            if self.attention_manager:
                self.attention_manager.reset()
        logger.info("IntelligenceManager state reset.")

    def update_user_profile(self, profile: UserProfileConfig) -> UserProfileConfig:
        """Update preferred user name and aliases and propagate across resolvers."""
        with self._lock:
            self.user_profile = profile
            self.context.user_profile = profile
            self.addressee_resolver.user_profile = profile
            logger.info("Updated intelligence user profile")
        return self.user_profile

    def process_segment(
        self, segment: TranscriptSegment, reply_monitor: Optional["ReplyMonitor"] = None,
    ) -> Dict[str, Any]:
        """Process a finalized speech transcript segment through the intelligence pipeline.

        Args:
            segment: Finalized transcript segment with speaker attribution and timestamps.

        Returns:
            Dictionary containing extracted intents, questions, and tasks.
        """
        if not self._active:
            return {}

        # Microphone audio always belongs to the local user, including when
        # speaker attribution is unavailable.
        if segment.source == "microphone" and segment.speaker_id != "user":
            segment = segment.model_copy(update={"speaker_id": "user", "speaker_display_name": "You"})

        with self._lock:
            # 1. Update rolling conversation context
            self.context.add_segment(segment)
            recent_segments = self.context.get_recent_segments(count=10)

            # 2. Retrieve active speakers
            active_speakers = (
                self.speaker_manager.get_speakers() if self.speaker_manager else []
            )

            # 3. Classify Intents
            intents = self.intent_classifier.classify_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=recent_segments[:-1],  # Context prior to current segment
            )

            # 4. Analyze Questions
            question = self.question_analyzer.analyze_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=recent_segments[:-1],
            )

            # 5. Extract or Update Tasks
            task, is_new_task = self.task_extractor.extract_from_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=recent_segments[:-1],
            )

            # 6. Topic Tracking
            self._update_conversation_topic(segment)

        # 7. Broadcast real-time events over WebSocket
        if intents:
            self._broadcast_threadsafe({
                "type": "intent_detected",
                "payload": {
                    "segment_id": segment.id,
                    "intents": [i.model_dump() for i in intents],
                },
            })

        if question:
            self._broadcast_threadsafe({
                "type": "question_detected",
                "payload": question.model_dump(),
            })

        if task:
            event_type = "task_detected" if is_new_task else "task_updated"
            self._broadcast_threadsafe({
                "type": event_type,
                "payload": task.model_dump(),
            })

        # 8. Phase 5: Attention Detection & Prioritization
        attention_event = None
        if self.attention_manager:
            publish = None
            wait_for_reply = False
            if question:
                publish = partial(self.attention_manager.process_question_event, question)
                wait_for_reply = question.addressee.type == AddresseeType.USER and question.requires_response
            elif task:
                is_dl = any(i.label == IntentCategory.DEADLINE_UPDATE for i in intents)
                publish = partial(
                    self.attention_manager.process_task_event, task=task,
                    is_deadline_change=is_dl,
                    segment=segment,
                )
                wait_for_reply = task.assigned_to.type == AddresseeType.USER and task.status == TaskStatus.ASSIGNED

            elif segment.source == "system_audio" and segment.speaker_id != "user":
                addressee = self.addressee_resolver.resolve_addressee(
                    segment.text, segment.speaker_id or "unknown", active_speakers,
                )
                if addressee.type == AddresseeType.USER:
                    publish = partial(self.attention_manager.process_direct_address, segment, addressee)
                    wait_for_reply = True

            if publish and reply_monitor and segment.source == "system_audio" and wait_for_reply:
                reply_monitor.watch(segment.end_time, publish)
            elif publish:
                attention_event = publish()

        return {
            "intents": intents,
            "question": question,
            "task": task,
            "is_new_task": is_new_task,
            "attention_event": attention_event,
        }

    def _update_conversation_topic(self, segment: TranscriptSegment) -> None:
        """Derive or update the high-level conversation topic from incoming segments."""
        topics = self.context.get_topics()
        text = segment.text.strip()
        words = [w.lower() for w in text.split() if len(w) > 3]

        if not topics:
            # Seed initial conversation topic
            first_topic = ConversationTopic(
                title=f"Discussion: {words[0].capitalize() if words else 'Meeting'}",
                summary=text[:80] + ("..." if len(text) > 80 else ""),
                keywords=words[:5],
                segment_ids=[segment.id],
            )
            self.context.register_topic(first_topic)
            self._broadcast_threadsafe({
                "type": "conversation_topic_updated",
                "payload": first_topic.model_dump(),
            })
        else:
            current_topic = topics[-1]
            if segment.id not in current_topic.segment_ids:
                current_topic.segment_ids.append(segment.id)
                current_topic.keywords = list(set(current_topic.keywords + words[:3]))[:8]
                current_topic.updated_at = time.time()
                self.context.register_topic(current_topic)

    def get_status(self) -> IntelligenceStatusResponse:
        """Return operational status and summary statistics."""
        with self._lock:
            tasks = self.context.get_tasks()
            questions = self.context.get_questions()
            topics = self.context.get_topics()

            active_tasks = [t for t in tasks if t.status not in ("completed", "cancelled")]
            unanswered_q = [q for q in questions if not q.is_answered and q.question_type != "rhetorical"]

            return IntelligenceStatusResponse(
                active=self._active,
                total_tasks=len(tasks),
                active_tasks=len(active_tasks),
                total_questions=len(questions),
                unanswered_questions=len(unanswered_q),
                active_topics=len(topics),
                user_profile=self.user_profile,
            )

    def get_tasks(self) -> List[ExtractedTask]:
        """Return all tracked conversation tasks."""
        return self.context.get_tasks()

    def get_questions(self) -> List[ExtractedQuestion]:
        """Return all tracked questions."""
        return self.context.get_questions()

    def get_topics(self) -> List[ConversationTopic]:
        """Return all conversation topics."""
        return self.context.get_topics()


# Global singleton instance
intelligence_manager = IntelligenceManager()


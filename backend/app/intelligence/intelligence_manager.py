"""Central coordinator for conversation intelligence, context tracking, and real-time event broadcasting."""

import asyncio
import logging
import re
import threading
import time
from functools import partial
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from app.diarization.speaker_manager import SpeakerManager
from app.intelligence.addressee_resolver import AddresseeResolver
from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.intent_classifier import IntentClassifier
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ConversationDecision,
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

_TOPIC_STOP_WORDS = {
    "that", "this", "with", "from", "have", "will", "would", "could", "should",
    "about", "there", "their", "they", "them", "been", "being", "were", "what",
    "when", "where", "which", "while", "your", "yours", "into", "just", "like",
    "know", "think", "going", "need", "needs", "want", "make", "sure", "some",
    "more", "also", "then", "than", "very", "here", "does", "done", "yeah",
    "okay", "right", "good", "well", "please", "thank", "thanks", "hello",
    "check", "checked", "look", "looks", "thing", "things", "stuff", "team",
    "everyone", "everybody", "guys", "folks", "still", "before", "after",
    "today", "tomorrow", "yesterday", "earlier", "already", "week", "monday",
    "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "friday's", "monday's", "tuesday's", "wednesday's", "thursday's",
    "can't", "don't", "won't", "it's", "that's", "we're", "you're",
    "i'll", "i'm", "let's", "actually", "probably", "maybe", "really",
    "welcome", "start", "awesome", "move", "switching", "gears", "prepare",
    "final", "share", "walk", "send", "sent", "loop", "sounds", "through",
}

_DECISION_PATTERN = re.compile(
    r"\b(we decided to|we(?:'ve| have)? agreed (?:to|on)|let's go with|we(?:'re| are) going with|decision is|it is decided|agreed,\s*we(?:'ll| will)|we(?:'ll| will) stick with)\b",
    re.IGNORECASE,
)


def _extract_topic_keywords(text: str) -> List[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z0-9'-]{2,}", text.lower())
    seen = set()
    keywords: List[str] = []
    for tok in tokens:
        if len(tok) < 4 or tok in _TOPIC_STOP_WORDS or tok in seen:
            continue
        seen.add(tok)
        keywords.append(tok)
    return keywords


def _format_context_snippet(segments: List[TranscriptSegment]) -> Optional[str]:
    if not segments:
        return None
    tail = segments[-2:]
    lines = [
        f"{seg.speaker_display_name or ('You' if seg.speaker_id == 'user' else 'Speaker')}: {seg.text.strip()}"
        for seg in tail
        if seg.text.strip()
    ]
    return " · ".join(lines) if lines else None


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
        try:
            from app.services.llm_service import llm_service
            llm_service.clear_session_brief()
        except Exception:
            pass
        logger.info("IntelligenceManager state reset.")

    def update_user_profile(self, profile: UserProfileConfig) -> UserProfileConfig:
        """Update preferred user name and aliases and propagate across resolvers."""
        with self._lock:
            self.user_profile = profile
            self.context.user_profile = profile
            self.addressee_resolver.user_profile = profile
            logger.info("Updated intelligence user profile")
        self._broadcast_threadsafe({
            "type": "user_profile_updated",
            "payload": self.user_profile.model_dump(),
        })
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
            previous_segments = recent_segments[:-1]
            context_snippet = _format_context_snippet(previous_segments)

            # 2. Retrieve active speakers
            active_speakers = (
                self.speaker_manager.get_speakers() if self.speaker_manager else []
            )

            # 3. Classify Intents
            intents = self.intent_classifier.classify_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=previous_segments,  # Context prior to current segment
            )

            # 4. Analyze Questions (and detect auto-resolved answers)
            question = self.question_analyzer.analyze_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=previous_segments,
            )
            answered_question = self.question_analyzer.last_answered_question

            # 5. Extract or Update Tasks
            task, is_new_task = self.task_extractor.extract_from_segment(
                segment=segment,
                active_speakers=active_speakers,
                recent_segments=previous_segments,
            )

            # 6. Extract explicit Decisions
            decision = self._extract_decision(segment, intents)

            # 7. Watchlist Keyword Detection (remote audio only)
            matched_keyword = self._find_watchlist_keyword(segment)

            # 8. Topic Tracking
            updated_topic = self._update_conversation_topic(segment)

        # 9. Broadcast real-time events over WebSocket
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

        if answered_question:
            self._broadcast_threadsafe({
                "type": "question_updated",
                "payload": answered_question.model_dump(),
            })

        if task:
            event_type = "task_detected" if is_new_task else "task_updated"
            self._broadcast_threadsafe({
                "type": event_type,
                "payload": task.model_dump(),
            })

        if decision:
            self._broadcast_threadsafe({
                "type": "decision_detected",
                "payload": decision.model_dump(),
            })

        if updated_topic:
            self._broadcast_threadsafe({
                "type": "conversation_topic_updated",
                "payload": updated_topic.model_dump(),
            })

        # 10. Phase 5: Attention Detection & Prioritization
        attention_event = None
        if self.attention_manager:
            if answered_question:
                self.attention_manager.process_question_event(answered_question)

            publish = None
            wait_for_reply = False
            if question:
                publish = partial(
                    self.attention_manager.process_question_event,
                    question,
                    context_snippet=context_snippet,
                )
                wait_for_reply = question.addressee.type == AddresseeType.USER and question.requires_response
            elif task:
                is_dl = any(i.label == IntentCategory.DEADLINE_UPDATE for i in intents)
                publish = partial(
                    self.attention_manager.process_task_event, task=task,
                    is_deadline_change=is_dl,
                    segment=segment,
                    context_snippet=context_snippet,
                )
                wait_for_reply = task.assigned_to.type == AddresseeType.USER and task.status == TaskStatus.ASSIGNED
            elif segment.source == "system_audio" and segment.speaker_id != "user":
                addressee = self.addressee_resolver.resolve_addressee(
                    segment.text, segment.speaker_id or "unknown", active_speakers,
                )
                if addressee.type == AddresseeType.USER:
                    publish = partial(
                        self.attention_manager.process_direct_address,
                        segment,
                        addressee,
                        context_snippet=context_snippet,
                    )
                    wait_for_reply = True
                elif matched_keyword:
                    publish = partial(
                        self.attention_manager.process_keyword_match,
                        segment,
                        matched_keyword,
                        context_snippet=context_snippet,
                    )

            if publish and reply_monitor and segment.source == "system_audio" and wait_for_reply:
                reply_monitor.watch(segment.end_time, publish)
            elif publish:
                attention_event = publish()

        return {
            "intents": intents,
            "question": question,
            "answered_question": answered_question,
            "task": task,
            "is_new_task": is_new_task,
            "decision": decision,
            "matched_keyword": matched_keyword,
            "attention_event": attention_event,
        }

    def _extract_decision(
        self,
        segment: TranscriptSegment,
        intents: List[IntentClassification],
    ) -> Optional[ConversationDecision]:
        """Extract explicit decisions spoken during the meeting."""
        has_decision = any(i.label == IntentCategory.DECISION for i in intents)
        match = _DECISION_PATTERN.search(segment.text)
        if not has_decision and not match:
            return None
        text = segment.text.strip()
        summary = re.sub(r"[.!?]+$", "", text).strip()
        if len(summary) > 96:
            summary = summary[:93].rsplit(" ", 1)[0] + "..."
        decision = ConversationDecision(
            text=text,
            summary=summary,
            speaker_id=segment.speaker_id or "unknown",
            speaker_name=segment.speaker_display_name or ("You" if segment.speaker_id == "user" else "Participant"),
            confidence=0.90 if match else 0.82,
            evidence_segment_ids=[segment.id],
        )
        self.context.register_decision(decision)
        return decision

    def _find_watchlist_keyword(self, segment: TranscriptSegment) -> Optional[str]:
        """Return the first configured watchlist keyword present in a remote utterance."""
        if segment.source != "system_audio" or segment.speaker_id == "user":
            return None
        text = segment.text.strip()
        if not text or not self.user_profile.watchlist_keywords:
            return None
        for kw in self.user_profile.watchlist_keywords:
            cleaned = kw.strip()
            if len(cleaned) < 2:
                continue
            if re.search(rf"(?<!\w){re.escape(cleaned)}(?!\w)", text, flags=re.IGNORECASE):
                return cleaned
        return None

    def _update_conversation_topic(self, segment: TranscriptSegment) -> Optional[ConversationTopic]:
        """Derive or rotate the active conversation topic using stop-word-filtered keywords."""
        topics = self.context.get_topics()
        text = segment.text.strip()
        words = _extract_topic_keywords(text)
        if not words:
            return None

        title_words = " ".join(w.capitalize() for w in words[:3])
        if not topics:
            first_topic = ConversationTopic(
                title=title_words,
                summary=text[:120] + ("..." if len(text) > 120 else ""),
                keywords=words[:6],
                segment_ids=[segment.id],
            )
            self.context.register_topic(first_topic)
            return first_topic

        current_topic = topics[-1]
        if segment.id in current_topic.segment_ids:
            return None

        overlap = len(set(words) & set(current_topic.keywords))
        # Rotate to a fresh topic when conversation shifts cleanly after several turns
        if len(current_topic.segment_ids) >= 3 and len(words) >= 2 and overlap == 0:
            current_topic.active = False
            self.context.register_topic(current_topic)
            new_topic = ConversationTopic(
                title=title_words,
                summary=text[:120] + ("..." if len(text) > 120 else ""),
                keywords=words[:6],
                segment_ids=[segment.id],
            )
            self.context.register_topic(new_topic)
            return new_topic

        current_topic.segment_ids.append(segment.id)
        merged = list(dict.fromkeys(current_topic.keywords + words[:3]))[:8]
        current_topic.keywords = merged
        if len(current_topic.summary) < 120:
            combined = f"{current_topic.summary} · {text}"
            current_topic.summary = combined[:140] + ("..." if len(combined) > 140 else "")
        current_topic.updated_at = time.time()
        self.context.register_topic(current_topic)
        return current_topic

    def create_manual_task(
        self,
        title: str,
        deadline_text: Optional[str] = None,
        assign_to_user: bool = True,
    ) -> ExtractedTask:
        """Create an action item manually during a call and broadcast it."""
        clean = title.strip()
        addressee = (
            Addressee(
                type=AddresseeType.USER,
                speaker_id="user",
                display_name="You",
                confidence=1.0,
                evidence_text="Added manually",
            )
            if assign_to_user
            else Addressee(
                type=AddresseeType.GROUP,
                speaker_id=None,
                display_name="Entire Team / Group",
                confidence=1.0,
                evidence_text="Added manually",
            )
        )
        task = ExtractedTask(
            title=clean,
            description=clean,
            assigned_to=addressee,
            assigned_by="user",
            assigned_by_name=self.user_profile.preferred_name or "You",
            deadline_text=deadline_text.strip() if deadline_text and deadline_text.strip() else None,
            status=TaskStatus.ASSIGNED,
            confidence=1.0,
            evidence_segment_ids=[],
        )
        self.context.register_task(task)
        self._broadcast_threadsafe({"type": "task_detected", "payload": task.model_dump()})
        return task

    def get_status(self) -> IntelligenceStatusResponse:
        """Return operational status and summary statistics."""
        with self._lock:
            tasks = self.context.get_tasks()
            questions = self.context.get_questions()
            topics = self.context.get_topics()
            decisions = self.context.get_decisions()
            segments = self.context.get_all_segments()

            active_tasks = [t for t in tasks if t.status not in ("completed", "cancelled")]
            unanswered_q = [q for q in questions if not q.is_answered and q.question_type != "rhetorical"]

            return IntelligenceStatusResponse(
                active=self._active,
                total_tasks=len(tasks),
                active_tasks=len(active_tasks),
                total_questions=len(questions),
                unanswered_questions=len(unanswered_q),
                active_topics=len(topics),
                total_decisions=len(decisions),
                bookmarked_segments=sum(1 for s in segments if s.bookmarked),
                user_profile=self.user_profile,
            )

    def get_decisions(self) -> List[ConversationDecision]:
        """Return all tracked conversation decisions."""
        return self.context.get_decisions()

    def get_segments(self) -> List[TranscriptSegment]:
        """Return all retained session transcript segments."""
        return self.context.get_all_segments()

    def toggle_segment_bookmark(self, segment_id: str) -> Optional[TranscriptSegment]:
        """Toggle bookmark state for a segment and broadcast update."""
        updated = self.context.toggle_segment_bookmark(segment_id)
        if updated:
            self._broadcast_threadsafe({"type": "segment_updated", "payload": updated.model_dump()})
        return updated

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


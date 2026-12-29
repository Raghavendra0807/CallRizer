"""Rolling conversation context management with bounded memory and session entity registries."""

from collections import deque
import logging
import threading
import time
from typing import Deque, Dict, List, Optional

from app.intelligence.models import (
    ConversationDecision,
    ConversationTopic,
    ExtractedQuestion,
    ExtractedTask,
    TaskStatus,
    UserProfileConfig,
)
from app.transcription.models import TranscriptSegment

logger = logging.getLogger(__name__)


class RollingConversationContext:
    """Maintains bounded recent conversation history, topics, tasks, and questions in session RAM."""

    def __init__(
        self,
        max_segments: int = 100,
        user_profile: Optional[UserProfileConfig] = None,
    ) -> None:
        self.max_segments = max_segments
        self._lock = threading.RLock()
        
        # Bounded transcript segment ring buffer
        self._segments: Deque[TranscriptSegment] = deque(maxlen=max_segments)
        self._segments_by_id: Dict[str, TranscriptSegment] = {}

        # Registries
        self._tasks: Dict[str, ExtractedTask] = {}
        self._questions: Dict[str, ExtractedQuestion] = {}
        self._topics: Dict[str, ConversationTopic] = {}
        self._decisions: Dict[str, ConversationDecision] = {}

        # User profile configuration
        self.user_profile = user_profile or UserProfileConfig()

    def reset(self) -> None:
        """Clear all session context, topics, tasks, and questions."""
        with self._lock:
            self._segments.clear()
            self._segments_by_id.clear()
            self._tasks.clear()
            self._questions.clear()
            self._topics.clear()
            self._decisions.clear()
        logger.info("Rolling conversation context reset.")

    # --- Transcript Segment Access ---

    def add_segment(self, segment: TranscriptSegment) -> None:
        """Append a newly finalized transcript segment to the rolling buffer."""
        with self._lock:
            # If buffer is full, remove the oldest segment from lookup map
            if len(self._segments) >= self.max_segments:
                oldest = self._segments[0]
                self._segments_by_id.pop(oldest.id, None)

            self._segments.append(segment)
            self._segments_by_id[segment.id] = segment

    def get_recent_segments(self, count: int = 10) -> List[TranscriptSegment]:
        """Return the most recent N transcript segments in chronological order."""
        with self._lock:
            return list(self._segments)[-count:]

    def get_segment(self, segment_id: str) -> Optional[TranscriptSegment]:
        """Look up a transcript segment by ID."""
        with self._lock:
            return self._segments_by_id.get(segment_id)

    def get_all_segments(self) -> List[TranscriptSegment]:
        """Return all retained segments in chronological order."""
        with self._lock:
            return list(self._segments)

    def toggle_segment_bookmark(self, segment_id: str) -> Optional[TranscriptSegment]:
        """Toggle bookmark flag on a retained session segment."""
        with self._lock:
            seg = self._segments_by_id.get(segment_id)
            if not seg:
                return None
            seg.bookmarked = not seg.bookmarked
            return seg.model_copy()

    def register_decision(self, decision: ConversationDecision) -> ConversationDecision:
        """Store an extracted conversation decision."""
        with self._lock:
            self._decisions[decision.decision_id] = decision
            return decision

    def get_decisions(self) -> List[ConversationDecision]:
        """Return all tracked conversation decisions."""
        with self._lock:
            return list(self._decisions.values())

    # --- Task Registry & Deduplication ---

    def register_task(self, task: ExtractedTask) -> ExtractedTask:
        """Store or update an extracted task."""
        with self._lock:
            task.last_updated_at = time.time()
            self._tasks[task.task_id] = task
            return task

    def get_tasks(self) -> List[ExtractedTask]:
        """Return all tracked conversation tasks."""
        with self._lock:
            return list(self._tasks.values())

    def get_task(self, task_id: str) -> Optional[ExtractedTask]:
        """Retrieve a specific task by ID."""
        with self._lock:
            return self._tasks.get(task_id)

    def find_matching_task(
        self,
        keywords: List[str],
        status_filter: Optional[List[TaskStatus]] = None,
    ) -> Optional[ExtractedTask]:
        """Search active tasks to match follow-up updates and avoid duplicates.
        
        Args:
            keywords: Tokenized terms from current utterance (e.g. ['security', 'audit', 'deadline']).
            status_filter: Permitted task statuses to consider (e.g. open tasks).
        """
        if not keywords:
            return None

        clean_kw = [k.lower().strip() for k in keywords if len(k.strip()) > 2]
        if not clean_kw:
            return None

        with self._lock:
            best_match: Optional[ExtractedTask] = None
            highest_score = 0

            for task in reversed(list(self._tasks.values())):
                if status_filter and task.status not in status_filter:
                    continue

                task_text = f"{task.title} {task.description}".lower()
                matches = sum(1 for kw in clean_kw if kw in task_text)

                if matches > highest_score and matches >= 1:
                    highest_score = matches
                    best_match = task

            return best_match

    # --- Question Registry ---

    def register_question(self, question: ExtractedQuestion) -> ExtractedQuestion:
        """Store or update an extracted question."""
        with self._lock:
            self._questions[question.question_id] = question
            return question

    def get_questions(self) -> List[ExtractedQuestion]:
        """Return all tracked conversation questions."""
        with self._lock:
            return list(self._questions.values())

    def get_question(self, question_id: str) -> Optional[ExtractedQuestion]:
        """Retrieve a question by ID."""
        with self._lock:
            return self._questions.get(question_id)

    def find_unanswered_questions(self) -> List[ExtractedQuestion]:
        """Return open questions awaiting response."""
        with self._lock:
            return [q for q in self._questions.values() if not q.is_answered and q.question_type != "rhetorical"]

    def mark_question_answered(
        self,
        question_id: str,
        answer_text: str,
        answering_speaker_id: str,
    ) -> Optional[ExtractedQuestion]:
        """Record an answer for a previously open question."""
        with self._lock:
            q = self._questions.get(question_id)
            if q:
                q.is_answered = True
                q.answer_text = answer_text
                q.answering_speaker_id = answering_speaker_id
            return q

    # --- Conversation Topics ---

    def register_topic(self, topic: ConversationTopic) -> ConversationTopic:
        """Register or update an active conversation topic."""
        with self._lock:
            topic.updated_at = time.time()
            self._topics[topic.topic_id] = topic
            return topic

    def get_topics(self) -> List[ConversationTopic]:
        """Return all conversation topics."""
        with self._lock:
            return list(self._topics.values())


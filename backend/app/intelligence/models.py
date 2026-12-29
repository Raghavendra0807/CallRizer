"""Pydantic schemas and structured domain models for conversation intelligence."""

from enum import Enum
import time
from typing import Any, Dict, List, Optional
import uuid
from pydantic import BaseModel, Field


class IntentCategory(str, Enum):
    """Categorical intent types for conversation statements."""
    GENERAL_DISCUSSION = "general_discussion"
    QUESTION = "question"
    DIRECT_QUESTION_TO_USER = "direct_question_to_user"
    REQUEST = "request"
    INSTRUCTION = "instruction"
    TASK_ASSIGNMENT = "task_assignment"
    SUGGESTION = "suggestion"
    COMMITMENT = "commitment"
    DECISION = "decision"
    DEADLINE_UPDATE = "deadline_update"
    FOLLOW_UP = "follow_up"
    ACKNOWLEDGEMENT = "acknowledgement"
    UNCLEAR = "unclear"


class AddresseeType(str, Enum):
    """Scope or recipient category of a conversational utterance."""
    USER = "user"
    SPECIFIC_SPEAKER = "specific_speaker"
    GROUP = "group"
    UNKNOWN = "unknown"


class TaskStatus(str, Enum):
    """Lifecycle state of an extracted action item or commitment."""
    PROPOSED = "proposed"
    ASSIGNED = "assigned"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    UNCERTAIN = "uncertain"


class QuestionType(str, Enum):
    """Functional classification of conversational questions."""
    DIRECT_TO_USER = "direct_to_user"
    DIRECT_TO_OTHER = "direct_to_other"
    GROUP = "group"
    RHETORICAL = "rhetorical"
    CLARIFICATION = "clarification"
    UNKNOWN = "unknown"


class Addressee(BaseModel):
    """Structured representation of the intended recipient of a statement or request."""
    type: AddresseeType = Field(..., description="Target recipient category")
    speaker_id: Optional[str] = Field(default=None, description="Speaker ID if directed to an identified participant")
    display_name: str = Field(..., description="Human-readable addressee label (e.g. 'You', 'Alice', 'Group')")
    confidence: float = Field(default=0.8, description="Confidence in addressee resolution (0.0 to 1.0)")
    evidence_text: Optional[str] = Field(default=None, description="Exact textual evidence (vocative name, pronoun) used")


class IntentClassification(BaseModel):
    """Intent prediction with auditable transcript segment references and evidence."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    segment_ids: List[str] = Field(..., description="IDs of source transcript segments")
    speaker_id: str = Field(..., description="Speaker who uttered the statement")
    start_time: float = Field(..., description="Start timestamp in monotonic seconds")
    end_time: float = Field(..., description="End timestamp in monotonic seconds")
    label: IntentCategory = Field(..., description="Primary classified intent")
    confidence: float = Field(..., description="Classification confidence (0.0 to 1.0)")
    explanation: str = Field(..., description="Concise reasoning for classification")
    evidence_text: str = Field(..., description="Verbatim text supporting this classification")


class ExtractedTask(BaseModel):
    """Structured action item, responsibility, or commitment extracted from the conversation."""
    task_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str = Field(..., description="Concise task title / action summary")
    description: str = Field(..., description="Full context and description of the required action")
    assigned_to: Addressee = Field(..., description="Intended task owner / assignee")
    assigned_by: str = Field(..., description="Speaker ID of the assigner or committer")
    assigned_by_name: str = Field(..., description="Display name of the assigner")
    deadline_text: Optional[str] = Field(default=None, description="Verbatim deadline phrase mentioned in conversation")
    normalized_deadline: Optional[str] = Field(default=None, description="Parsed ISO 8601 deadline date/time if resolvable")
    status: TaskStatus = Field(default=TaskStatus.PROPOSED, description="Current lifecycle state")
    confidence: float = Field(..., description="Confidence score reflecting explicitness vs inference (0.0 to 1.0)")
    evidence_segment_ids: List[str] = Field(..., description="Transcript segments directly supporting this task")
    created_at: float = Field(default_factory=time.time)
    last_updated_at: float = Field(default_factory=time.time)


class ExtractedQuestion(BaseModel):
    """Question identified in conversation with answer status and recipient analysis."""
    question_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    text: str = Field(..., description="Question utterance text")
    speaker_id: str = Field(..., description="Speaker asking the question")
    speaker_name: str = Field(..., description="Display name of asking speaker")
    addressee: Addressee = Field(..., description="Target recipient of the question")
    question_type: QuestionType = Field(..., description="Category of question")
    requires_response: bool = Field(default=False, description="True if local user is expected to respond")
    is_answered: bool = Field(default=False, description="True if subsequent conversation answered the question")
    answer_text: Optional[str] = Field(default=None, description="Text providing the answer if resolved")
    answering_speaker_id: Optional[str] = Field(default=None, description="Speaker who provided the answer")
    confidence: float = Field(default=0.85, description="Confidence in question detection")
    evidence_segment_ids: List[str] = Field(..., description="Transcript segments supporting this question")
    created_at: float = Field(default_factory=time.time)


class ConversationDecision(BaseModel):
    """Explicit team or individual decision captured from the conversation."""
    decision_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    text: str = Field(..., description="Verbatim decision utterance")
    summary: str = Field(..., description="Concise decision summary")
    speaker_id: str = Field(..., description="Speaker who stated the decision")
    speaker_name: str = Field(..., description="Display name of the speaker")
    confidence: float = Field(default=0.88)
    evidence_segment_ids: List[str] = Field(default_factory=list)
    created_at: float = Field(default_factory=time.time)


class ConversationTopic(BaseModel):
    """High-level conversation thread or subject matter cluster."""
    topic_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str = Field(..., description="Topic label")
    summary: str = Field(..., description="Brief rolling summary")
    keywords: List[str] = Field(default_factory=list, description="Extracted key concepts")
    active: bool = Field(default=True, description="True if topic is currently under discussion")
    segment_ids: List[str] = Field(default_factory=list, description="Associated transcript segment IDs")
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)


class UserProfileConfig(BaseModel):
    """Configuration for local user identity and name aliases for addressee resolution."""
    preferred_name: str = Field(default="You", description="User's preferred display name (e.g. 'Raghav', 'Krishna')")
    aliases: List[str] = Field(
        default_factory=list,
        description="Alternative names or handles referring to the local user",
    )
    recognition_aliases: List[str] = Field(
        default_factory=list, max_length=12,
        description="Known speech recognition spellings used for direct-address detection only",
    )
    watchlist_keywords: List[str] = Field(
        default_factory=list, max_length=25,
        description="Custom trigger keywords or project terms that raise an attention alert",
    )
    local_speaker_id: str = Field(default="user", description="Speaker ID representing the local user")


class IntelligenceStatusResponse(BaseModel):
    """Operational status and telemetry for the conversation intelligence engine."""
    active: bool = True
    total_tasks: int = 0
    active_tasks: int = 0
    total_questions: int = 0
    unanswered_questions: int = 0
    active_topics: int = 0
    total_decisions: int = 0
    bookmarked_segments: int = 0
    user_profile: UserProfileConfig = Field(default_factory=UserProfileConfig)


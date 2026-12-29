"""Question analysis and response tracking engine."""

import re
from typing import List, Optional

from app.diarization.models import Speaker
from app.intelligence.addressee_resolver import AddresseeResolver, is_question
from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.models import (
    AddresseeType,
    ExtractedQuestion,
    QuestionType,
)
from app.transcription.models import TranscriptSegment


class QuestionAnalyzer:
    """Detects, categorizes, and tracks conversational questions and answers."""

    def __init__(
        self,
        context: RollingConversationContext,
        addressee_resolver: Optional[AddresseeResolver] = None,
    ) -> None:
        self.context = context
        self.addressee_resolver = addressee_resolver or AddresseeResolver(context.user_profile)

        self._rhetorical_patterns = [
            r"\bwho wouldn\'t\b",
            r"\bwho knows\b",
            r"\bwhy not\b",
            r"\bisn\'t it obvious\b",
            r"\bwho cares\b",
            r"\bdoes it (even )?matter\b",
        ]
        self.last_answered_question: Optional[ExtractedQuestion] = None

    def analyze_segment(
        self,
        segment: TranscriptSegment,
        active_speakers: List[Speaker],
        recent_segments: Optional[List[TranscriptSegment]] = None,
    ) -> Optional[ExtractedQuestion]:
        """Analyze a transcript segment to determine if it is a question and classify it.

        Args:
            segment: Finalized transcript segment.
            active_speakers: Active conversation participants.
            recent_segments: Recent history for context.

        Returns:
            ExtractedQuestion if the utterance is a question, else None.
        """
        text = segment.text.strip()
        lower = text.lower()
        self.last_answered_question = None

        # Resolve addressee
        addressee = self.addressee_resolver.resolve_addressee(
            text=text,
            speaking_speaker_id=segment.speaker_id or "unknown",
            active_speakers=active_speakers,
            recent_segments=recent_segments,
        )

        if not is_question(text, addressee):
            self._check_for_answers(segment)
            return None

        # Check rhetorical
        is_rhetorical = any(re.search(pat, lower) for pat in self._rhetorical_patterns)
        if is_rhetorical:
            q_type = QuestionType.RHETORICAL
            requires_response = False
            conf = 0.90
        elif addressee.type == AddresseeType.USER and segment.speaker_id != "user":
            q_type = QuestionType.DIRECT_TO_USER
            requires_response = True
            conf = 0.95
        elif addressee.type == AddresseeType.SPECIFIC_SPEAKER:
            q_type = QuestionType.DIRECT_TO_OTHER
            requires_response = False
            conf = 0.90
        elif addressee.type == AddresseeType.GROUP:
            q_type = QuestionType.GROUP
            requires_response = False
            conf = 0.85
        elif re.search(r"\b(mean|clarify|repeat|say again)\b", lower):
            q_type = QuestionType.CLARIFICATION
            requires_response = (addressee.type == AddresseeType.USER)
            conf = 0.80
        else:
            q_type = QuestionType.UNKNOWN
            requires_response = False
            conf = 0.65

        # Find speaker display name
        spk_name = segment.speaker_display_name or (
            "You" if segment.speaker_id == "user" else "Participant"
        )

        question = ExtractedQuestion(
            text=text,
            speaker_id=segment.speaker_id or "unknown",
            speaker_name=spk_name,
            addressee=addressee,
            question_type=q_type,
            requires_response=requires_response,
            is_answered=False,
            confidence=conf,
            evidence_segment_ids=[segment.id],
        )

        self.context.register_question(question)
        return question

    def _check_for_answers(self, segment: TranscriptSegment) -> None:
        """Check if this utterance provides an answer to a pending question."""
        open_questions = self.context.find_unanswered_questions()
        if not open_questions:
            return

        text = segment.text.strip()
        lower = text.lower()
        self.last_answered_question = None
        spk_id = segment.speaker_id or "unknown"

        # Check the most recent open question
        latest_q = open_questions[-1]
        
        # If the question was directed to this speaker or to group/user, and this speaker responded
        if (
            latest_q.addressee.type in (AddresseeType.GROUP, AddresseeType.UNKNOWN)
            or (latest_q.addressee.speaker_id == spk_id)
            or (latest_q.addressee.type == AddresseeType.USER and spk_id == "user")
        ):
            # If not another question, treat as potential answer
            if "?" not in text and len(text.split()) >= 2:
                resolved = self.context.mark_question_answered(
                    question_id=latest_q.question_id,
                    answer_text=text,
                    answering_speaker_id=spk_id,
                )
                self.last_answered_question = resolved


"""Multi-label intent classification engine with evidence grounding."""

import re
from typing import List, Optional

from app.diarization.models import Speaker
from app.intelligence.addressee_resolver import AddresseeResolver, is_question
from app.intelligence.models import (
    AddresseeType,
    IntentCategory,
    IntentClassification,
)
from app.transcription.models import TranscriptSegment


class IntentClassifier:
    """Classifies conversation utterances into auditable structured intent categories."""

    def __init__(self, addressee_resolver: Optional[AddresseeResolver] = None) -> None:
        self.addressee_resolver = addressee_resolver or AddresseeResolver()

        # Regex patterns for intent detection
        self._patterns = {
            "acknowledgement": re.compile(
                r"^(okay|ok|got it|sounds good|understood|sure|right|yes|yeah|yep|thanks|thank you|agreed)[\.!]?$",
                re.IGNORECASE,
            ),
            "commitment": re.compile(
                r"\b(i\'ll|i will|i can|i am going to|i\'m going to|i will take care of|i\'ll handle|count me in|i promise)\b",
                re.IGNORECASE,
            ),
            "deadline_update": re.compile(
                r"\b(move\s+(.*)?deadline|push\s+(.*)?deadline|change\s+(.*)?deadline|reschedule\s+(.*)?to|push\s+(it|that)\s+to|deadline\s+(.*)?is|due\s+by)\b",
                re.IGNORECASE,
            ),
            "decision": re.compile(
                r"\b(we decided to|let\'s go with|decision is|we have agreed to|agreed,|it is decided)\b",
                re.IGNORECASE,
            ),
            "suggestion": re.compile(
                r"\b(maybe we (could|can|should)|what if we|how about we|i suggest|perhaps we)\b",
                re.IGNORECASE,
            ),
            "request": re.compile(
                r"\b(could you|can you|would you|would you mind|please|do you mind)\b",
                re.IGNORECASE,
            ),
            "instruction": re.compile(
                r"\b(make sure (to|you)|ensure that|remember to|don\'t forget to|you must|you have to)\b",
                re.IGNORECASE,
            ),
            "task_assignment": re.compile(
                r"\b(need(s)? to|please (finish|handle|complete|prepare|create|review|implement|do|take care of)|responsible for|assigned to|your task is|we need to|(can|could) you (prepare|finish|complete|implement|build|create))\b",
                re.IGNORECASE,
            ),
            "follow_up": re.compile(
                r"\b(following up on|any update on|how is the .* (going|coming along)|status of)\b",
                re.IGNORECASE,
            ),
            "rhetorical": re.compile(
                r"\b(who wouldn\'t|who knows|why not|isn\'t it obvious|who cares|does it matter)\b",
                re.IGNORECASE,
            ),
            "unclear": re.compile(
                r"\b(someone should probably|check that thing|whatever|stuff like that|or something)\b",
                re.IGNORECASE,
            ),
        }

    def classify_segment(
        self,
        segment: TranscriptSegment,
        active_speakers: List[Speaker],
        recent_segments: Optional[List[TranscriptSegment]] = None,
    ) -> List[IntentClassification]:
        """Classify a single transcript segment into one or more grounded intents.

        Args:
            segment: Finalized speech transcript segment.
            active_speakers: Active session speakers for addressee resolution.
            recent_segments: Preceding conversation segments for context.

        Returns:
            List of IntentClassification models with evidence and confidence.
        """
        text = segment.text.strip()
        lower = text.lower()
        classifications: List[IntentClassification] = []

        # 1. Resolve addressee for this utterance
        addressee = self.addressee_resolver.resolve_addressee(
            text=text,
            speaking_speaker_id=segment.speaker_id or "unknown",
            active_speakers=active_speakers,
            recent_segments=recent_segments,
        )

        question_detected = is_question(text, addressee)

        # 2. Check for Short Acknowledgement
        if self._patterns["acknowledgement"].search(text):
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.ACKNOWLEDGEMENT,
                    confidence=0.95,
                    explanation="Short conversational confirmation / acknowledgement",
                    evidence_text=text,
                )
            )
            return classifications

        # 3. Check for Deadline Update
        deadline_match = self._patterns["deadline_update"].search(text)
        if deadline_match:
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.DEADLINE_UPDATE,
                    confidence=0.90,
                    explanation="Statement alters or sets a timeline or deadline",
                    evidence_text=text[deadline_match.start() :],
                )
            )

        # 4. Check for Commitment (1st-person pledge)
        commitment_match = self._patterns["commitment"].search(text)
        if commitment_match and not question_detected:
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.COMMITMENT,
                    confidence=0.92,
                    explanation=f"Speaker pledged personal commitment via '{commitment_match.group(0)}'",
                    evidence_text=text[commitment_match.start() :],
                )
            )

        # 5. Check for Decision
        decision_match = self._patterns["decision"].search(text)
        if decision_match:
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.DECISION,
                    confidence=0.88,
                    explanation="Statement declares a group or individual consensus decision",
                    evidence_text=text[decision_match.start() :],
                )
            )

        # 6. Check for Task Assignment / Request
        task_match = self._patterns["task_assignment"].search(text)
        req_match = self._patterns["request"].search(text)

        if task_match or (req_match and not question_detected):
            target_label = (
                IntentCategory.TASK_ASSIGNMENT
                if (task_match and addressee.type != AddresseeType.UNKNOWN)
                else IntentCategory.REQUEST
            )
            conf = 0.90 if addressee.type == AddresseeType.USER else 0.80
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=target_label,
                    confidence=conf,
                    explanation=f"Actionable directive assigned to {addressee.display_name}",
                    evidence_text=text,
                )
            )

        # 7. Check for Questions
        if question_detected:
            # Check rhetorical
            if self._patterns["rhetorical"].search(text):
                classifications.append(
                    IntentClassification(
                        segment_ids=[segment.id],
                        speaker_id=segment.speaker_id or "unknown",
                        start_time=segment.start_time,
                        end_time=segment.end_time,
                        label=IntentCategory.QUESTION,
                        confidence=0.85,
                        explanation="Rhetorical question not requiring response",
                        evidence_text=text,
                    )
                )
            elif addressee.type == AddresseeType.USER and segment.speaker_id != "user":
                classifications.append(
                    IntentClassification(
                        segment_ids=[segment.id],
                        speaker_id=segment.speaker_id or "unknown",
                        start_time=segment.start_time,
                        end_time=segment.end_time,
                        label=IntentCategory.DIRECT_QUESTION_TO_USER,
                        confidence=0.92,
                        explanation=f"Direct question explicitly addressing the local user ({addressee.evidence_text})",
                        evidence_text=text,
                    )
                )
            else:
                classifications.append(
                    IntentClassification(
                        segment_ids=[segment.id],
                        speaker_id=segment.speaker_id or "unknown",
                        start_time=segment.start_time,
                        end_time=segment.end_time,
                        label=IntentCategory.QUESTION,
                        confidence=0.88,
                        explanation=f"Question addressed to {addressee.display_name}",
                        evidence_text=text,
                    )
                )

        # 8. Check for Suggestion
        sugg_match = self._patterns["suggestion"].search(text)
        if sugg_match:
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.SUGGESTION,
                    confidence=0.85,
                    explanation="Proposing a recommendation or alternative",
                    evidence_text=text[sugg_match.start() :],
                )
            )

        # 9. Check for Unclear / Ambiguous
        if self._patterns["unclear"].search(text):
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.UNCLEAR,
                    confidence=0.60,
                    explanation="Statement lacks clear recipient, actionable spec, or deadline",
                    evidence_text=text,
                )
            )

        # 10. Fallback: General Discussion if no specific intent was detected
        if not classifications:
            classifications.append(
                IntentClassification(
                    segment_ids=[segment.id],
                    speaker_id=segment.speaker_id or "unknown",
                    start_time=segment.start_time,
                    end_time=segment.end_time,
                    label=IntentCategory.GENERAL_DISCUSSION,
                    confidence=0.80,
                    explanation="General conversational discourse or observation",
                    evidence_text=text,
                )
            )

        return classifications

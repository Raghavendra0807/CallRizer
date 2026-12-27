"""Addressee and recipient resolution using vocatives, speaker roles, and context."""

import re
import unicodedata
from typing import List, Optional

from app.diarization.models import Speaker
from app.intelligence.models import Addressee, AddresseeType, UserProfileConfig
from app.transcription.models import TranscriptSegment


_DIRECT_CONTINUATION = re.compile(
    r"^(?:(?:can|could|would|will|did|do|should|are)\s+you|"
    r"please\b|(?:share|check|review|send|show|tell|take|open|unmute|give|walk)\s+"
    r"(?:you|your|the|this|that|me|us)\b)",
    re.IGNORECASE,
)


def match_vocative(text: str, name: str) -> Optional[re.Match]:
    """Find a name used to address someone, including unpunctuated speech."""
    name = name.strip()
    if not name or name.casefold() == "you":
        return None
    label = re.escape(name)
    # Without punctuation, "Alex can you ..." is a vocative, whereas
    # "Alex can present" or "Alex is ready" is usually third-person speech.
    continuation = (
        r"(?:(?:can|could|would|will|did|do|should|are)\s+you|"
        r"is\s+(?:there|this|that|it)|how|what|when|where|why|please|you|"
        r"(?:share|check|review|send|show|open|give)\s+(?:your|the|this|that|me))\b"
    )
    return re.search(
        rf"(?:^|[.!?]\s+)(?:hey[ ,]+|hi[ ,]+|hello[ ,]+)?{label}"
        rf"(?=\s*[,!?.]|$|\s+{continuation})"
        rf"|\bhey\s+{label}(?!\w)|,\s*{label}(?=\s*[,!?.]|$)",
        text, flags=re.IGNORECASE,
    )


def is_question(text: str, addressee: Addressee) -> bool:
    if "?" in text:
        return True
    # Speech recognition may drop both the comma after a name and the question mark.
    lead = (addressee.evidence_text or "").strip()
    if lead and text.casefold().startswith(lead.casefold()):
        text = text[len(lead):].lstrip(" ,!")
    return bool(re.match(r"^(?:can|could|would|will|should|is|are|do|does|did|who|what|when|where|why|how)\b", text, re.I))


def matches_spoken_name(recognized: str, configured: str) -> bool:
    """Allow similar-sounding spellings of longer names in clear direct requests."""
    def consonants(name: str) -> str:
        name = unicodedata.normalize("NFKD", name.casefold()).encode("ascii", "ignore").decode()
        name = re.sub(r"([bcdfgkpt])h", r"\1", name)
        return re.sub(r"[^bcdfghjklmnpqrstvwxyz]", "", name)

    if min(len(recognized), len(configured)) < 5 or abs(len(recognized) - len(configured)) > 2:
        return False
    if not configured.isalpha() or recognized[:2].casefold() != configured[:2].casefold():
        return False
    key = consonants(recognized)
    return len(key) >= 3 and key == consonants(configured)


class AddresseeResolver:
    """Resolves whether an utterance is directed to the user, a specific speaker, the group, or unknown."""

    def __init__(self, user_profile: Optional[UserProfileConfig] = None) -> None:
        self.user_profile = user_profile or UserProfileConfig()

        # Group vocatives and indefinite pronouns
        self.group_patterns = [
            r"\b(everyone|everybody|team|all|folks|people|guys|y\'all|we|us|let\'s)\b",
            r"\b(somebody|someone|anyone|anybody)\b",
        ]

    def resolve_addressee(
        self,
        text: str,
        speaking_speaker_id: str,
        active_speakers: List[Speaker],
        recent_segments: Optional[List[TranscriptSegment]] = None,
    ) -> Addressee:
        """Determine the intended recipient of a statement or request.

        Args:
            text: Utterance text.
            speaking_speaker_id: Speaker who produced this utterance.
            active_speakers: List of active conversation participants.
            recent_segments: Preceding conversation segments for context.

        Returns:
            Resolved Addressee structure with confidence and textual evidence.
        """
        clean_text = text.strip()
        lower_text = clean_text.lower()

        # 1. Check for vocatives addressing the local user
        user_names = [self.user_profile.preferred_name.lower()] + [
            a.lower() for a in self.user_profile.aliases
        ]
        # Also include display name of 'user' speaker if present in active_speakers
        for spk in active_speakers:
            if spk.is_local_user or spk.id == "user":
                if spk.display_name.lower() not in user_names:
                    user_names.append(spk.display_name.lower())

        for name in user_names:
            match = match_vocative(lower_text, name)
            if match:
                # If the speaking speaker is the local user, they are not addressing themselves
                if speaking_speaker_id != "user":
                    return Addressee(
                        type=AddresseeType.USER,
                        speaker_id="user",
                        display_name="You",
                        confidence=0.95,
                        evidence_text=clean_text[match.start() : match.end()].strip(),
                    )

        # 2. Check for vocatives addressing specific remote participants
        for spk in active_speakers:
            if spk.is_local_user or spk.id == "user":
                continue

            spk_names = [spk.display_name.lower(), spk.id.lower()]
            for name in spk_names:
                match = match_vocative(lower_text, name)
                if match and speaking_speaker_id != spk.id:
                    return Addressee(
                        type=AddresseeType.SPECIFIC_SPEAKER,
                        speaker_id=spk.id,
                        display_name=spk.display_name,
                        confidence=0.92,
                        evidence_text=clean_text[match.start() : match.end()].strip(),
                    )

        # Speech recognizers can spell a name phonetically. Require an explicit
        # question or an imperative before treating that spelling as the user.
        request = re.match(
            r"^(?:(?:hey|hi|hello)[ ,]+)?([^\W\d_]+)[,.!]?\s+"
            r"(?:(?:can|could|would|will|did|do|should|are)\s+you|"
            r"please|share|check|review|send|show|tell|take|open|unmute|give|walk)\b",
            clean_text, flags=re.IGNORECASE,
        )
        if request and speaking_speaker_id != "user" and any(
            matches_spoken_name(request.group(1), name) for name in user_names
        ):
            return Addressee(
                type=AddresseeType.USER, speaker_id="user", display_name="You",
                confidence=0.9, evidence_text=clean_text[:request.end(1)],
            )

        # Apply user-confirmed recognizer spellings after checking real participant names.
        # Require an isolated callout or a clear request to limit false alerts.
        if speaking_speaker_id != "user":
            for alias in self.user_profile.recognition_aliases:
                alias = alias.strip()
                if not alias or alias.casefold() == "you":
                    continue
                match = re.match(
                    rf"^(?:(?:hey|hi|hello)[ ,]+)?{re.escape(alias)}(?!\w)",
                    clean_text, re.IGNORECASE,
                )
                if match:
                    continuation = clean_text[match.end():].lstrip(" ,.!?:")
                    if not continuation or _DIRECT_CONTINUATION.match(continuation):
                        return Addressee(
                            type=AddresseeType.USER, speaker_id="user", display_name="You",
                            confidence=0.9, evidence_text=match.group(),
                        )

        # 3. Check for group or collective address
        for pat in self.group_patterns:
            match = re.search(pat, lower_text)
            if match:
                matched_word = match.group(0)
                # Check if it's "we" or "let's" at the beginning of sentence
                if matched_word in ("we", "let's", "us"):
                    if re.search(r"\b(we\s+need\s+to|we\s+should|let\'s|we\s+have\s+to)\b", lower_text):
                        return Addressee(
                            type=AddresseeType.GROUP,
                            display_name="Entire Team / Group",
                            confidence=0.85,
                            evidence_text=matched_word,
                        )
                else:
                    return Addressee(
                        type=AddresseeType.GROUP,
                        display_name="Entire Team / Group",
                        confidence=0.88,
                        evidence_text=matched_word,
                    )

        # 4. Check for second-person pronoun "you"
        you_match = re.search(r"\b(you|your|you\'re|yours)\b", lower_text)
        if you_match:
            # Contextual analysis: Was the immediate preceding turn spoken by the local user?
            if recent_segments and len(recent_segments) > 0:
                prev = recent_segments[-1]
                # If local user just spoke, a direct response using "you" likely addresses the user
                if speaking_speaker_id != "user" and (prev.source == "microphone" or prev.speaker_id == "user"):
                    return Addressee(
                        type=AddresseeType.USER,
                        speaker_id="user",
                        display_name="You",
                        confidence=0.72,
                        evidence_text="you (response to user turn)",
                    )
                # Or if another remote speaker spoke, it might address that speaker
                elif prev.speaker_id and prev.speaker_id != speaking_speaker_id:
                    for spk in active_speakers:
                        if spk.id == prev.speaker_id:
                            return Addressee(
                                type=AddresseeType.SPECIFIC_SPEAKER,
                                speaker_id=spk.id,
                                display_name=spk.display_name,
                                confidence=0.65,
                                evidence_text=f"you (response to {spk.display_name})",
                            )

            # In multi-speaker group audio without a vocative or clear turn pair, "you" is uncertain
            return Addressee(
                type=AddresseeType.UNKNOWN,
                speaker_id=None,
                display_name="Unspecified Recipient",
                confidence=0.45,
                evidence_text="you (ambiguous addressee)",
            )

        # 5. Default fallback: Unspecified / General
        return Addressee(
            type=AddresseeType.UNKNOWN,
            speaker_id=None,
            display_name="General Context",
            confidence=0.35,
            evidence_text=None,
        )


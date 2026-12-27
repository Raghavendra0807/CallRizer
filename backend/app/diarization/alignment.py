"""Alignment utilities between faster-whisper word timestamps and speaker turns."""

from typing import Any, Dict, List, Optional
from app.diarization.models import SpeakerTurn


def align_words_to_speakers(
    words: List[Dict[str, Any]],
    speaker_turns: List[SpeakerTurn],
) -> List[Dict[str, Any]]:
    """Align word-level timestamps to speaker turns based on temporal overlap.

    Args:
        words: List of dicts with 'word', 'start', 'end', and 'probability'.
        speaker_turns: Ordered list of SpeakerTurn intervals.

    Returns:
        List of word dicts augmented with 'speaker_id' and 'speaker_display_name'.
    """
    if not words or not speaker_turns:
        return words

    aligned: List[Dict[str, Any]] = []
    turn_idx = 0
    num_turns = len(speaker_turns)

    for word in words:
        w_start = word.get("start", 0.0)
        w_end = word.get("end", w_start)
        w_mid = (w_start + w_end) / 2.0

        # Advance turn index if needed
        while turn_idx < num_turns - 1 and w_mid > speaker_turns[turn_idx].end_time:
            turn_idx += 1

        curr_turn = speaker_turns[turn_idx]
        word_copy = dict(word)
        word_copy["speaker_id"] = curr_turn.speaker_id
        word_copy["speaker_display_name"] = curr_turn.speaker_display_name
        aligned.append(word_copy)

    return aligned


def format_word_tokens(whisper_words: Any, offset_time: float = 0.0) -> List[Dict[str, Any]]:
    """Convert faster-whisper word objects to serializable dictionaries with absolute timestamps.

    Args:
        whisper_words: Iterable of faster-whisper Word objects (has .start, .end, .word, .probability).
        offset_time: Monotonic start timestamp of the segment.

    Returns:
        List of dictionaries suitable for JSON serialization and API response.
    """
    if not whisper_words:
        return []

    words_out: List[Dict[str, Any]] = []
    for w in whisper_words:
        w_start = getattr(w, "start", 0.0)
        w_end = getattr(w, "end", w_start)
        word_text = getattr(w, "word", "")
        prob = getattr(w, "probability", 1.0)

        words_out.append({
            "word": word_text,
            "start": round(offset_time + float(w_start), 3),
            "end": round(offset_time + float(w_end), 3),
            "probability": round(float(prob), 3) if prob is not None else 1.0,
        })

    return words_out

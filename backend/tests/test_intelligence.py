"""Comprehensive unit and integration tests for Phase 4 Conversation Intelligence & Context Understanding."""

import threading
import time

import numpy as np
import pytest

from app.audio.audio_buffer import AudioChunk, AudioRingBuffer
from app.diarization.models import Speaker
from app.intelligence.addressee_resolver import AddresseeResolver
from app.intelligence.context_manager import RollingConversationContext
from app.intelligence.intent_classifier import IntentClassifier
from app.intelligence.models import (
    AddresseeType,
    ExtractedTask,
    IntentCategory,
    QuestionType,
    TaskStatus,
    UserProfileConfig,
)
from app.intelligence.question_analyzer import QuestionAnalyzer
from app.intelligence.reference_resolver import ReferenceResolver
from app.intelligence.task_extractor import TaskExtractor
from app.transcription.models import TranscriptSegment
from app.transcription import reply_monitor as reply_monitor_module


def create_segment(
    text: str,
    speaker_id: str = "speaker_1",
    speaker_name: str = "Speaker 1",
    source: str = "system_audio",
    seg_id: str = "seg_test",
) -> TranscriptSegment:
    """Helper to generate mock TranscriptSegment instances."""
    now = time.time()
    return TranscriptSegment(
        id=seg_id,
        text=text,
        source=source,
        start_time=1.0,
        end_time=3.0,
        created_at=now,
        duration=2.0,
        speaker_id=speaker_id,
        speaker_display_name=speaker_name,
        confidence=0.95,
        status="final",
    )


# --- 1. Addressee Resolution Tests ---

def test_addressee_vocative_to_user():
    """Utterance calling user's configured name must resolve to USER with high confidence."""
    user_profile = UserProfileConfig(preferred_name="Raghav", aliases=["Raghav", "Host"])
    resolver = AddresseeResolver(user_profile=user_profile)
    active_speakers = [
        Speaker(id="user", display_name="You", is_local_user=True, first_seen=0, last_seen=0),
        Speaker(id="speaker_1", display_name="Alice", is_local_user=False, first_seen=0, last_seen=0),
    ]

    addressee = resolver.resolve_addressee(
        text="Raghav, can you review the document?",
        speaking_speaker_id="speaker_1",
        active_speakers=active_speakers,
    )
    assert addressee.type == AddresseeType.USER
    assert addressee.speaker_id == "user"
    assert addressee.confidence >= 0.90
    assert "raghav" in addressee.evidence_text.lower()


def test_addressee_vocative_to_other_speaker():
    """Utterance calling a remote speaker's name must resolve to SPECIFIC_SPEAKER."""
    resolver = AddresseeResolver()
    active_speakers = [
        Speaker(id="user", display_name="You", is_local_user=True, first_seen=0, last_seen=0),
        Speaker(id="speaker_2", display_name="Alice", is_local_user=False, first_seen=0, last_seen=0),
    ]

    addressee = resolver.resolve_addressee(
        text="Alice, please handle the database migration.",
        speaking_speaker_id="user",
        active_speakers=active_speakers,
    )
    assert addressee.type == AddresseeType.SPECIFIC_SPEAKER
    assert addressee.speaker_id == "speaker_2"
    assert addressee.display_name == "Alice"
    assert addressee.confidence >= 0.90


def test_addressee_group_indefinite():
    """'Somebody' or 'We need to' must resolve to GROUP without attributing to the local user."""
    resolver = AddresseeResolver()
    addressee = resolver.resolve_addressee(
        text="Can somebody finish the report?",
        speaking_speaker_id="speaker_1",
        active_speakers=[],
    )
    assert addressee.type == AddresseeType.GROUP
    assert addressee.speaker_id is None
    assert addressee.confidence >= 0.80


def test_addressee_ambiguous_you():
    """'You' in multi-speaker audio without vocative must resolve to UNKNOWN."""
    resolver = AddresseeResolver()
    addressee = resolver.resolve_addressee(
        text="You need to send the file.",
        speaking_speaker_id="speaker_1",
        active_speakers=[
            Speaker(id="user", display_name="You", is_local_user=True, first_seen=0, last_seen=0),
            Speaker(id="speaker_2", display_name="Bob", is_local_user=False, first_seen=0, last_seen=0),
        ],
        recent_segments=[],
    )
    assert addressee.type == AddresseeType.UNKNOWN
    assert addressee.confidence < 0.60


# --- 2. Intent Classification Tests ---

def test_intent_general_discussion():
    """General discourse should be classified as GENERAL_DISCUSSION."""
    classifier = IntentClassifier()
    seg = create_segment("The weather in London is quite cloudy today.")
    intents = classifier.classify_segment(seg, active_speakers=[])
    assert len(intents) >= 1
    assert intents[0].label == IntentCategory.GENERAL_DISCUSSION


def test_intent_direct_question_to_user():
    """Question calling user by name must yield DIRECT_QUESTION_TO_USER."""
    user_profile = UserProfileConfig(preferred_name="Raghav")
    resolver = AddresseeResolver(user_profile=user_profile)
    classifier = IntentClassifier(addressee_resolver=resolver)
    seg = create_segment("Raghav, what is the status of the API?")
    intents = classifier.classify_segment(seg, active_speakers=[])
    labels = [i.label for i in intents]
    assert IntentCategory.DIRECT_QUESTION_TO_USER in labels


def test_intent_commitment():
    """Pledges with 'I will' / 'I'll handle' must yield COMMITMENT."""
    classifier = IntentClassifier()
    seg = create_segment("I will handle the authentication system.")
    intents = classifier.classify_segment(seg, active_speakers=[])
    labels = [i.label for i in intents]
    assert IntentCategory.COMMITMENT in labels


def test_intent_deadline_update():
    """Deadline modifications must yield DEADLINE_UPDATE."""
    classifier = IntentClassifier()
    seg = create_segment("Actually, move the deadline to Monday.")
    intents = classifier.classify_segment(seg, active_speakers=[])
    labels = [i.label for i in intents]
    assert IntentCategory.DEADLINE_UPDATE in labels


# --- 3. Question Analyzer Tests ---

def test_question_rhetorical():
    """Rhetorical queries must be identified with requires_response=False."""
    context = RollingConversationContext()
    analyzer = QuestionAnalyzer(context=context)
    seg = create_segment("Who wouldn't want faster inference speed?")
    q = analyzer.analyze_segment(seg, active_speakers=[])
    assert q is not None
    assert q.question_type == QuestionType.RHETORICAL
    assert q.requires_response is False


def test_question_direct_to_user_requires_response():
    """Questions to user must set requires_response=True."""
    context = RollingConversationContext(user_profile=UserProfileConfig(preferred_name="Raghav"))
    analyzer = QuestionAnalyzer(context=context)
    seg = create_segment("Raghav, did you run the test suite?")
    q = analyzer.analyze_segment(seg, active_speakers=[])
    assert q is not None
    assert q.question_type == QuestionType.DIRECT_TO_USER
    assert q.requires_response is True


def test_question_subsequent_answer_resolution():
    """A subsequent utterance answering a question should mark is_answered=True."""
    context = RollingConversationContext()
    analyzer = QuestionAnalyzer(context=context)

    # 1. Ask question
    q_seg = create_segment("Can someone check the server?", seg_id="q1")
    q = analyzer.analyze_segment(q_seg, active_speakers=[])
    assert q.is_answered is False

    # 2. Answer question
    ans_seg = create_segment("I checked it and all services are running green.", speaker_id="user", seg_id="ans1")
    analyzer.analyze_segment(ans_seg, active_speakers=[])

    resolved_q = context.get_question(q.question_id)
    assert resolved_q.is_answered is True
    assert "checked it" in resolved_q.answer_text


# --- 4. Task Extraction & Deduplication Tests ---

def test_task_extraction_explicit_user_assignment():
    """Direct assignment to user must set status=ASSIGNED and assignee=USER."""
    context = RollingConversationContext(user_profile=UserProfileConfig(preferred_name="Raghav"))
    extractor = TaskExtractor(context=context)

    seg = create_segment("Raghav, please finish the security audit by Thursday.")
    task, is_new = extractor.extract_from_segment(seg, active_speakers=[])
    assert task is not None
    assert is_new is True
    assert task.assigned_to.type == AddresseeType.USER
    assert task.status == TaskStatus.ASSIGNED
    assert task.deadline_text is not None
    assert "thursday" in task.deadline_text.lower()
    assert task.normalized_deadline is not None


def test_task_extraction_group_responsibility():
    """Group statement must set status=PROPOSED and must NOT assign to user."""
    context = RollingConversationContext()
    extractor = TaskExtractor(context=context)

    seg = create_segment("We need to test the backup server by Friday.")
    task, is_new = extractor.extract_from_segment(seg, active_speakers=[])
    assert task is not None
    assert task.assigned_to.type == AddresseeType.GROUP
    assert task.assigned_to.display_name != "You"
    assert task.status == TaskStatus.PROPOSED


def test_task_deadline_update_without_duplication():
    """Follow-up moving deadline must update existing task without creating a duplicate."""
    context = RollingConversationContext()
    extractor = TaskExtractor(context=context)

    # Turn 1: Create task
    seg1 = create_segment("We need to complete the security audit.", seg_id="s1")
    task1, is_new1 = extractor.extract_from_segment(seg1, active_speakers=[])
    assert is_new1 is True

    # Turn 2: Move deadline for the audit
    seg2 = create_segment("Actually, move that audit deadline to Friday.", seg_id="s2")
    task2, is_new2 = extractor.extract_from_segment(seg2, active_speakers=[seg1])
    assert is_new2 is False
    assert task2.task_id == task1.task_id
    assert "friday" in task2.deadline_text.lower()
    assert len(context.get_tasks()) == 1


def test_task_acceptance_by_user():
    """User commitment to an open task must transition status to ACCEPTED."""
    context = RollingConversationContext()
    extractor = TaskExtractor(context=context)

    # 1. Remote participant requests audit
    seg1 = create_segment("We need someone to handle the security audit.", speaker_id="speaker_1", seg_id="s1")
    task1, _ = extractor.extract_from_segment(seg1, active_speakers=[])

    # 2. Local user accepts
    seg2 = create_segment("Sure, I'll take care of the security audit.", speaker_id="user", seg_id="s2")
    task2, is_new2 = extractor.extract_from_segment(seg2, active_speakers=[])
    assert is_new2 is False
    assert task2.task_id == task1.task_id
    assert task2.status == TaskStatus.ACCEPTED
    assert task2.assigned_to.type == AddresseeType.USER


def test_task_ambiguous_uncertainty():
    """Ambiguous statements must produce UNCERTAIN task with low confidence."""
    context = RollingConversationContext()
    extractor = TaskExtractor(context=context)

    seg = create_segment("Someone should probably check that thing.")
    task, is_new = extractor.extract_from_segment(seg, active_speakers=[])
    assert task is not None
    assert task.status == TaskStatus.UNCERTAIN
    assert task.confidence <= 0.50
    assert task.assigned_to.type == AddresseeType.UNKNOWN


def test_context_bounded_memory():
    """Context buffer must discard oldest segments when max_segments is reached."""
    context = RollingConversationContext(max_segments=5)
    for i in range(10):
        seg = create_segment(f"Message number {i}", seg_id=f"seg_{i}")
        context.add_segment(seg)

    recent = context.get_recent_segments(10)
    assert len(recent) == 5
    assert recent[0].id == "seg_5"
    assert recent[-1].id == "seg_9"
    assert context.get_segment("seg_0") is None
    assert context.get_segment("seg_9") is not None


# --- 5. REST API Endpoint Tests ---

def test_api_intelligence_status(client):
    """GET /intelligence/status returns operational metrics."""
    resp = client.get("/intelligence/status")
    assert resp.status_code == 200
    data = resp.json()
    assert "active" in data
    assert "total_tasks" in data
    assert "user_profile" in data


def test_api_intelligence_tasks_and_patch(client):
    """GET and PATCH /intelligence/tasks/{id} updates task lifecycle."""
    # Register a task directly in context
    from app.intelligence.intelligence_manager import intelligence_manager
    task = ExtractedTask(
        title="Test Task",
        description="Verify endpoints",
        assigned_to={"type": "user", "display_name": "You", "confidence": 1.0},
        assigned_by="user",
        assigned_by_name="You",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["test"],
    )
    intelligence_manager.context.register_task(task)

    # GET
    resp = client.get("/intelligence/tasks")
    assert resp.status_code == 200
    tasks = resp.json()
    assert any(t["task_id"] == task.task_id for t in tasks)

    # PATCH
    patch_resp = client.patch(
        f"/intelligence/tasks/{task.task_id}",
        json={"status": "completed", "deadline_text": "Done today"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "completed"


def test_api_user_profile(client):
    """GET and PATCH /intelligence/user-profile updates user preferred name."""
    get_resp = client.get("/intelligence/user-profile")
    assert get_resp.status_code == 200

    patch_resp = client.patch(
        "/intelligence/user-profile",
        json={"preferred_name": "Raghav", "aliases": ["Raghav", "Host", "Lead"]},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["preferred_name"] == "Raghav"


def test_api_intelligence_reset(client):
    """POST /intelligence/reset clears session intelligence state."""
    resp = client.post("/intelligence/reset")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"



@pytest.mark.parametrize("words, expected", [
    ("Krish can you prepare the meeting notes", "direct_question"),
    ("Krishna, the next slide is yours.", "direct_address"),
    ("It's your turn, Krish.", "direct_address"),
    ("Krishna, please finish the report by Friday.", "task_assigned"),
    ("Krishna is ready to present.", None),
    ("Has anyone seen Krishna?", None),
    ("Can I get your input?", None),
])
def test_remote_address_alert_contains_speaker_and_original_words(words, expected):
    from app.attention.attention_manager import AttentionManager
    from app.intelligence.intelligence_manager import IntelligenceManager

    intelligence = IntelligenceManager(user_profile=UserProfileConfig(preferred_name="Krishna", aliases=["Krish"]))
    attention = AttentionManager()
    intelligence.set_attention_manager(attention)
    result = intelligence.process_segment(create_segment(words, speaker_name="Maya"))
    alerts = [event for event in attention.get_events() if event.notification_recommendation == "immediate"]
    if expected is None:
        assert not alerts
        return
    assert len(alerts) == 1
    alert = alerts[0]
    assert result["attention_event"] == alert
    assert alert.event_type == expected
    assert alert.spoken_text == words
    assert alert.speaker_name == "Maya"


def test_unconfigured_names_and_microphone_do_not_trigger_direct_alerts():
    from app.attention.attention_manager import AttentionManager
    from app.intelligence.intelligence_manager import IntelligenceManager

    intelligence = IntelligenceManager()
    attention = AttentionManager()
    intelligence.set_attention_manager(attention)
    words = "Krishna, can you hear me?"
    intelligence.process_segment(create_segment(words))
    intelligence.update_user_profile(UserProfileConfig(preferred_name="Krishna"))
    intelligence.process_segment(create_segment(words, source="microphone", speaker_id=None))
    assert not any(event.requires_attention for event in attention.get_events())


@pytest.mark.parametrize("words, expect_alert", [
    ("Drago", True),
    ("Drago, share your screen.", True),
    ("Drago can you share your screen?", True),
    ("Drago checked the logs.", False),
    ("I sent the deck to Drago.", False),
])
def test_confirmed_recognition_alias_triggers_only_direct_alert(words, expect_alert):
    from app.attention.attention_manager import AttentionManager
    from app.intelligence.intelligence_manager import IntelligenceManager

    attention = AttentionManager()
    intelligence = IntelligenceManager(user_profile=UserProfileConfig(
        preferred_name="Raghavendra", aliases=["Raghav"], recognition_aliases=["Drago"],
    ))
    intelligence.set_attention_manager(attention)
    intelligence.process_segment(create_segment(words))
    alerts = [event for event in attention.get_events() if event.notification_recommendation == "immediate"]
    assert bool(alerts) == expect_alert
    if alerts:
        assert alerts[0].spoken_text == words


def test_recognition_alias_does_not_override_a_real_participant():
    profile = UserProfileConfig(preferred_name="Raghav", recognition_aliases=["Drago"])
    resolver = AddresseeResolver(profile)
    drago = Speaker(id="named_speaker", display_name="Drago", first_seen=1.0, last_seen=2.0)
    resolved = resolver.resolve_addressee("Drago, share your screen.", "caller", [drago])
    assert resolved.type == AddresseeType.SPECIFIC_SPEAKER
    assert resolved.speaker_id == drago.id


@pytest.mark.parametrize("words, reply_offset, policy, should_notify", [
    ("Raghav checked the logs.", None, (3, False), False),
    ("Ragav checked the logs.", None, (3, False), False),
    ("Ragov, share your screen.", None, (3, True), True),
    ("Raghav, can you check the error rate?", 0.3, (3, True), False),
    ("Raghav, can you check the error rate?", 0.3, (3, False), True),
    ("Raghav, can you check the error rate?", 0.3, (0, True), True),
    ("Raghav, can you check the error rate?", 1.3, (1, True), True),
    ("Raghav, can you check the error rate?", None, (3, True), True),
    ("Raghav, can you check the error rate?", 3.2, (3, True), True),
    ("Raghav, share your screen.", None, (3, False), True),
])
def test_direct_request_waits_for_microphone_reply(monkeypatch, words, reply_offset, policy, should_notify):
    from app.attention.attention_manager import AttentionManager
    from app.intelligence.intelligence_manager import IntelligenceManager

    class VoiceDetector:
        def process_chunk(self, data):
            return bool(data[0]), 0.0, 0.0

    monkeypatch.setattr(reply_monitor_module, "SileroVAD", VoiceDetector)
    attention = AttentionManager()
    intelligence = IntelligenceManager(user_profile=UserProfileConfig(preferred_name="Raghav"))
    intelligence.set_attention_manager(attention)
    mic_buffer = AudioRingBuffer(stream_type="microphone")
    monitor = reply_monitor_module.ReplyMonitor(mic_buffer, policy=lambda: policy)
    cycle_finished = threading.Event()
    resolve_due = monitor._resolve_due

    def resolve_after_capture(now):
        resolve_due(now)
        if monitor._processed_until >= request_end + 3.0:
            cycle_finished.set()

    request_end = time.monotonic() - 4.0
    monkeypatch.setattr(monitor, "_resolve_due", resolve_after_capture)

    def push_mic(timestamp, speech):
        mic_buffer.push(AudioChunk(
            data=np.full(1600, speech, dtype=np.float32),
            timestamp=timestamp, wall_time=time.time(), sample_rate=16000,
            channels=1, duration=0.1, stream_type="microphone",
        ))

    try:
        if reply_offset is not None:
            push_mic(request_end + reply_offset, True)
        push_mic(request_end + 3.4, False)
        assert cycle_finished.wait(timeout=2)
        cycle_finished.clear()

        segment = create_segment(words, speaker_name="Maya").model_copy(update={"end_time": request_end})
        intelligence.process_segment(segment, reply_monitor=monitor)
        assert cycle_finished.wait(timeout=2)
        alerts = [event for event in attention.get_events() if event.notification_recommendation == "immediate"]
        assert len(alerts) == int(should_notify)
        if should_notify:
            assert alerts[0].spoken_text == words
            assert alerts[0].speaker_name == "Maya"
    finally:
        monitor.stop()

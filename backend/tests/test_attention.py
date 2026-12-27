"""Comprehensive unit and integration tests for Phase 5 Attention Detection & Prioritization."""

import time
import pytest
from fastapi.testclient import TestClient

from app.attention.attention_manager import AttentionManager
from app.attention.cooldown_manager import CooldownManager
from app.attention.deduplication import DeduplicationTracker, is_deadline_tightened
from app.attention.models import (
    AttentionEvent,
    AttentionEventType,
    AttentionPreferences,
    NotificationRecommendation,
    NotificationStatus,
    PriorityLevel,
)
from app.attention.notification_policy import NotificationPolicyEngine
from app.attention.priority_classifier import PriorityClassifier
from app.attention.scoring_engine import AttentionScoringEngine
from app.attention.summary_engine import ContextualSummaryEngine
from app.intelligence.intelligence_manager import IntelligenceManager
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    QuestionType,
    TaskStatus,
    UserProfileConfig,
)
from app.main import app
from app.transcription.models import TranscriptSegment


# --- Helper Fixtures & Constructors ---

def make_task(
    title: str = "Test Task",
    assigned_to_type: AddresseeType = AddresseeType.USER,
    assigned_to_id: str = "user",
    assigned_by: str = "speaker_1",
    assigned_by_name: str = "Alice",
    deadline_text: str = None,
    status: TaskStatus = TaskStatus.ASSIGNED,
    task_id: str = "t_1",
) -> ExtractedTask:
    return ExtractedTask(
        task_id=task_id,
        title=title,
        description=f"Description for {title}",
        assigned_to=Addressee(type=assigned_to_type, speaker_id=assigned_to_id, display_name="You" if assigned_to_type == AddresseeType.USER else "Bob"),
        assigned_by=assigned_by,
        assigned_by_name=assigned_by_name,
        deadline_text=deadline_text,
        status=status,
        confidence=0.9,
        evidence_segment_ids=["seg_1"],
    )


def make_question(
    text: str = "Can you send the report?",
    speaker_id: str = "speaker_1",
    speaker_name: str = "Alice",
    addressee_type: AddresseeType = AddresseeType.USER,
    question_type: QuestionType = QuestionType.DIRECT_TO_USER,
    requires_response: bool = True,
    is_answered: bool = False,
    question_id: str = "q_1",
) -> ExtractedQuestion:
    return ExtractedQuestion(
        question_id=question_id,
        text=text,
        speaker_id=speaker_id,
        speaker_name=speaker_name,
        addressee=Addressee(type=addressee_type, display_name="You" if addressee_type == AddresseeType.USER else "Group"),
        question_type=question_type,
        requires_response=requires_response,
        is_answered=is_answered,
        confidence=0.9,
        evidence_segment_ids=["seg_1"],
    )


# --- 1. Scoring Engine Tests ---

def test_score_direct_question_to_user():
    engine = AttentionScoringEngine()
    q = make_question(question_type=QuestionType.DIRECT_TO_USER, addressee_type=AddresseeType.USER)
    score, reason = engine.score_question_event(q)
    assert score >= 80.0
    assert "Direct question addressing user" in reason
    assert "User is the target recipient" in reason


def test_score_task_assigned_to_user():
    engine = AttentionScoringEngine()
    task = make_task(assigned_to_type=AddresseeType.USER, status=TaskStatus.ASSIGNED)
    score, reason = engine.score_task_event(task, AttentionEventType.TASK_ASSIGNED)
    assert score >= 75.0
    assert "Actionable task assigned to user" in reason
    assert "Local user is designated owner" in reason


def test_score_task_assigned_to_other():
    engine = AttentionScoringEngine()
    task = make_task(assigned_to_type=AddresseeType.SPECIFIC_SPEAKER, assigned_to_id="speaker_2")
    score, reason = engine.score_task_event(task, AttentionEventType.TASK_ASSIGNED)
    assert score < 35.0
    assert "Task assigned to remote participant" in reason


def test_score_group_responsibility():
    engine = AttentionScoringEngine()
    task = make_task(assigned_to_type=AddresseeType.GROUP, status=TaskStatus.PROPOSED)
    score, reason = engine.score_task_event(task, AttentionEventType.TASK_ASSIGNED)
    assert 25.0 <= score <= 60.0
    assert "Group shared responsibility" in reason


def test_score_rhetorical_question():
    engine = AttentionScoringEngine()
    q = make_question(text="Who knows?", question_type=QuestionType.RHETORICAL)
    score, reason = engine.score_question_event(q)
    assert score <= 10.0
    assert "rhetorical" in reason.lower()


def test_score_ambiguous_assignment():
    engine = AttentionScoringEngine()
    task = make_task(status=TaskStatus.UNCERTAIN)
    score, reason = engine.score_task_event(task, AttentionEventType.TASK_ASSIGNED)
    assert score <= 45.0
    assert "ambiguous" in reason.lower() or "uncertain" in reason.lower()


def test_score_deadline_urgency():
    engine = AttentionScoringEngine()
    task_today = make_task(deadline_text="by today")
    score_today, reason_today = engine.score_task_event(task_today, AttentionEventType.TASK_ASSIGNED)

    task_general = make_task(deadline_text=None)
    score_general, _ = engine.score_task_event(task_general, AttentionEventType.TASK_ASSIGNED)

    assert score_today > score_general
    assert "Immediate deadline" in reason_today


def test_score_deadline_change_earlier():
    engine = AttentionScoringEngine()
    task = make_task(deadline_text="today")
    score, reason = engine.score_task_event(task, AttentionEventType.DEADLINE_CHANGE, is_earlier_deadline=True)
    assert score >= 85.0
    assert "Deadline moved earlier" in reason


def test_score_question_answered_penalty():
    engine = AttentionScoringEngine()
    q_unanswered = make_question(is_answered=False)
    score_unanswered, _ = engine.score_question_event(q_unanswered)

    q_answered = make_question(is_answered=True)
    score_answered, reason_answered = engine.score_question_event(q_answered)

    assert score_answered < score_unanswered
    assert "already answered" in reason_answered.lower()


# --- 2. Priority Classification Tests ---

def test_priority_classifier_bands():
    classifier = PriorityClassifier()
    # Critical
    p, req = classifier.classify_priority(90.0, AttentionEventType.DIRECT_QUESTION)
    assert p == PriorityLevel.CRITICAL
    assert req is True

    # High
    p, req = classifier.classify_priority(75.0, AttentionEventType.TASK_ASSIGNED)
    assert p == PriorityLevel.HIGH
    assert req is True

    # Medium
    p, req = classifier.classify_priority(50.0, AttentionEventType.TASK_ASSIGNED)
    assert p == PriorityLevel.MEDIUM
    assert req is False

    # Low
    p, req = classifier.classify_priority(20.0, AttentionEventType.TASK_ASSIGNED)
    assert p == PriorityLevel.LOW
    assert req is False


def test_priority_classifier_safety_guardrails():
    classifier = PriorityClassifier()

    # Rhetorical question forced to LOW even if score is high
    q_rhet = make_question(question_type=QuestionType.RHETORICAL)
    p, req = classifier.classify_priority(88.0, AttentionEventType.DIRECT_QUESTION, question=q_rhet)
    assert p == PriorityLevel.LOW
    assert req is False

    # Answered question forced to LOW
    q_ans = make_question(is_answered=True)
    p, req = classifier.classify_priority(90.0, AttentionEventType.DIRECT_QUESTION, question=q_ans)
    assert p == PriorityLevel.LOW
    assert req is False

    # Ambiguous task capped at MEDIUM
    t_unc = make_task(status=TaskStatus.UNCERTAIN)
    p, req = classifier.classify_priority(88.0, AttentionEventType.TASK_ASSIGNED, task=t_unc)
    assert p == PriorityLevel.MEDIUM


# --- 3. Notification Policy Tests ---

def test_notification_policy_recommendations():
    policy = NotificationPolicyEngine()

    # Critical -> IMMEDIATE
    rec = policy.evaluate_policy(PriorityLevel.CRITICAL, AttentionEventType.DIRECT_QUESTION, requires_attention=True)
    assert rec == NotificationRecommendation.IMMEDIATE

    # High -> IMMEDIATE
    rec = policy.evaluate_policy(PriorityLevel.HIGH, AttentionEventType.TASK_ASSIGNED, requires_attention=True)
    assert rec == NotificationRecommendation.IMMEDIATE

    # Cooldown suppression -> SUPPRESS
    rec = policy.evaluate_policy(PriorityLevel.HIGH, AttentionEventType.TASK_ASSIGNED, requires_attention=True, is_cooldown_suppressed=True)
    assert rec == NotificationRecommendation.SUPPRESS

    # Digest Mode
    prefs = AttentionPreferences(enable_digest_mode=True)
    policy_digest = NotificationPolicyEngine(prefs)
    rec = policy_digest.evaluate_policy(PriorityLevel.MEDIUM, AttentionEventType.TASK_ASSIGNED, requires_attention=False)
    assert rec == NotificationRecommendation.DIGEST

    # Preference disabled
    prefs_no_q = AttentionPreferences(alert_on_direct_questions=False)
    policy_no_q = NotificationPolicyEngine(prefs_no_q)
    rec = policy_no_q.evaluate_policy(PriorityLevel.HIGH, AttentionEventType.DIRECT_QUESTION, requires_attention=True)
    assert rec == NotificationRecommendation.SILENT


# --- 4. Deduplication & Cooldown Tests ---

def test_deduplication_and_cooldown_tracking():
    dedup = DeduplicationTracker()
    cooldown = CooldownManager(default_cooldown_seconds=30.0)
    task = make_task(task_id="task_123", deadline_text="by Friday")

    # 1st encounter: not duplicate
    is_dup, is_mat, fp = dedup.check_task_duplicate(task, AttentionEventType.TASK_ASSIGNED, cooldown_seconds=30.0, current_time=100.0)
    assert is_dup is False
    assert is_mat is False

    # Simulate alert recorded
    cooldown.record_alert(fp, current_time=100.0)

    # 2nd encounter within cooldown (at t=110s): duplicate!
    is_dup2, is_mat2, _ = dedup.check_task_duplicate(task, AttentionEventType.TASK_ASSIGNED, cooldown_seconds=30.0, current_time=110.0)
    assert is_dup2 is True
    assert is_mat2 is False
    assert cooldown.is_on_cooldown(fp, cooldown_seconds=30.0, current_time=110.0) is True

    # 3rd encounter after cooldown (at t=135s): cooldown expired!
    assert cooldown.is_on_cooldown(fp, cooldown_seconds=30.0, current_time=135.0) is False

    # Material escalation: deadline moved from Friday to today
    task_escalated = make_task(task_id="task_123", deadline_text="today")
    is_dup3, is_mat3, _ = dedup.check_task_duplicate(task_escalated, AttentionEventType.TASK_ASSIGNED, cooldown_seconds=30.0, current_time=115.0)
    assert is_mat3 is True
    assert is_deadline_tightened("by Friday", "today") is True


# --- 5. Attention Manager & Lifecycle Tests ---

def test_attention_manager_lifecycle():
    manager = AttentionManager()
    manager.reset()

    task = make_task(task_id="lifecycle_task", title="Deploy v1.0", deadline_text="today")
    event = manager.process_task_event(task, current_time=100.0)

    assert event.priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH)
    assert event.notification_recommendation == NotificationRecommendation.IMMEDIATE
    assert event.acknowledged is False

    # Acknowledge
    ack_event = manager.acknowledge_event(event.attention_event_id, current_time=105.0)
    assert ack_event is not None
    assert ack_event.acknowledged is True
    assert ack_event.notification_status == NotificationStatus.ACKNOWLEDGED

    # Repeated identical task within cooldown after acknowledgement -> suppressed
    dup_event = manager.process_task_event(task, current_time=110.0)
    assert dup_event.notification_recommendation == NotificationRecommendation.SUPPRESS
    assert dup_event.notification_status == NotificationStatus.SUPPRESSED

    # Dismiss
    dism_event = manager.dismiss_event(event.attention_event_id, current_time=115.0)
    assert dism_event.notification_status == NotificationStatus.DISMISSED


def test_attention_summary_generation():
    manager = AttentionManager()
    manager.reset()

    task = make_task(title="Fix login bug", deadline_text="tomorrow")
    q = make_question(text="Where is the report?", requires_response=True, is_answered=False)

    summary = manager.get_summary(tasks=[task], questions=[q])
    assert summary.assigned_tasks_count == 1
    assert summary.direct_questions_count == 1
    assert any("Fix login bug" in d for d in summary.upcoming_deadlines)


# --- 6. Integration & REST API Tests ---

def test_api_attention_endpoints():
    client = TestClient(app)

    # 1. Status
    res = client.get("/attention/status")
    assert res.status_code == 200
    data = res.json()
    assert data["active"] is True
    assert "preferences" in data

    # 2. Preferences GET & PATCH
    prefs_res = client.get("/attention/preferences")
    assert prefs_res.status_code == 200
    prefs = prefs_res.json()
    prefs["cooldown_seconds"] = 45
    prefs["enable_digest_mode"] = True

    patch_res = client.patch("/attention/preferences", json=prefs)
    assert patch_res.status_code == 200
    updated_prefs = patch_res.json()
    assert updated_prefs["cooldown_seconds"] == 45
    assert updated_prefs["enable_digest_mode"] is True

    # 3. Summary
    sum_res = client.get("/attention/summary")
    assert sum_res.status_code == 200
    assert "upcoming_deadlines" in sum_res.json()

    # 4. Reset
    reset_res = client.post("/attention/reset")
    assert reset_res.status_code == 200
    assert reset_res.json()["status"] == "ok"


# --- 7. Phase 6: Desktop Notification Lifecycle Tests ---

def test_notification_delivery_lifecycle_and_idempotency():
    manager = AttentionManager()
    manager.reset()

    task = make_task(title="Deploy Release v2", deadline_text="today")
    event = manager.process_task_event(task, current_time=100.0)

    # Initial state should be RECOMMENDED, not marked NOTIFIED before delivery confirmed
    assert event.notification_recommendation == NotificationRecommendation.IMMEDIATE
    assert event.notification_status == NotificationStatus.RECOMMENDED
    assert event.delivered_at is None

    # Report delivery confirmed
    delivered_event = manager.record_notification_delivered(event.attention_event_id, native_id=42, current_time=102.0)
    assert delivered_event is not None
    assert delivered_event.notification_status == NotificationStatus.NOTIFIED
    assert delivered_event.delivered_at == 102.0
    assert delivered_event.native_notification_id == 42
    assert delivered_event.delivery_error is None

    # Idempotent re-reporting should succeed and preserve initial delivery timestamp
    repeat_event = manager.record_notification_delivered(event.attention_event_id, native_id=42, current_time=105.0)
    assert repeat_event is not None
    assert repeat_event.delivered_at == 102.0
    assert repeat_event.notification_status == NotificationStatus.NOTIFIED


def test_notification_delivery_failure_handling():
    manager = AttentionManager()
    manager.reset()

    q = make_question(text="Can you review this pull request?")
    event = manager.process_question_event(q, current_time=200.0)

    # Report failure (e.g. OS permission denied or display error)
    failed_event = manager.record_notification_failed(event.attention_event_id, error="OS notification permission denied", current_time=201.0)
    assert failed_event is not None
    assert failed_event.notification_status == NotificationStatus.FAILED
    assert failed_event.delivery_error == "OS notification permission denied"
    assert failed_event.delivery_attempted_at == 201.0
    assert failed_event.delivered_at is None


def test_notification_acknowledge_and_dismiss_after_delivery():
    manager = AttentionManager()
    manager.reset()

    task = make_task(title="Update Security Keys")
    event = manager.process_task_event(task, current_time=300.0)

    # Delivery confirmed
    manager.record_notification_delivered(event.attention_event_id, native_id=99, current_time=301.0)

    # User acknowledges alert
    ack_event = manager.acknowledge_event(event.attention_event_id, current_time=305.0)
    assert ack_event.notification_status == NotificationStatus.ACKNOWLEDGED
    assert ack_event.acknowledged is True

    # Subsequent delivery report does NOT revert acknowledged status
    re_deliv = manager.record_notification_delivered(event.attention_event_id, native_id=99, current_time=306.0)
    assert re_deliv.notification_status == NotificationStatus.ACKNOWLEDGED


def test_notification_invalid_event_id_and_transitions():
    manager = AttentionManager()
    manager.reset()

    # Non-existent ID returns None
    assert manager.record_notification_delivered("non_existent_id") is None
    assert manager.record_notification_failed("non_existent_id", error="Err") is None


def test_quiet_mode_policies():
    # Quiet mode active
    prefs = AttentionPreferences(quiet_mode=True, quiet_mode_override_critical=True)
    policy = NotificationPolicyEngine(prefs)

    # High priority -> SILENT in quiet mode
    rec_high = policy.evaluate_policy(PriorityLevel.HIGH, AttentionEventType.TASK_ASSIGNED, requires_attention=True)
    assert rec_high == NotificationRecommendation.SILENT

    # Critical priority -> IMMEDIATE (override allowed)
    rec_crit = policy.evaluate_policy(PriorityLevel.CRITICAL, AttentionEventType.TASK_ASSIGNED, requires_attention=True)
    assert rec_crit == NotificationRecommendation.IMMEDIATE

    # Critical override disabled -> SILENT
    prefs_no_override = AttentionPreferences(quiet_mode=True, quiet_mode_override_critical=False)
    policy_no_override = NotificationPolicyEngine(prefs_no_override)
    rec_crit_suppressed = policy_no_override.evaluate_policy(PriorityLevel.CRITICAL, AttentionEventType.TASK_ASSIGNED, requires_attention=True)
    assert rec_crit_suppressed == NotificationRecommendation.SILENT


def test_api_notification_delivery_endpoints():
    client = TestClient(app)

    # Reset
    client.post("/attention/reset")

    # Get status
    notif_status_res = client.get("/attention/notification-status")
    assert notif_status_res.status_code == 200
    st_data = notif_status_res.json()
    assert "total_delivered" in st_data
    assert "total_failed" in st_data
    assert "quiet_mode" in st_data

    # 404 for non-existent event delivery
    bad_res = client.post("/attention/events/missing_123/notification-delivered", json={"native_notification_id": 1})
    assert bad_res.status_code == 404

    bad_fail = client.post("/attention/events/missing_123/notification-failed", json={"error": "failed"})
    assert bad_fail.status_code == 404



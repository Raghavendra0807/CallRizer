"""Phase 6 Desktop Notification & Delivery Lifecycle Verification Benchmark."""

import os
import sys
import time
import tracemalloc

# Ensure backend root is on sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from fastapi.testclient import TestClient
from app.attention.attention_manager import AttentionManager
from app.attention.models import (
    AttentionEventType,
    AttentionPreferences,
    NotificationRecommendation,
    NotificationStatus,
    PriorityLevel,
)
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    QuestionType,
    TaskStatus,
)
from app.main import app


def run_notification_verification():
    print("=" * 78)
    print("CALLRIZER - PHASE 6: DESKTOP NOTIFICATIONS & HUD LIFECYCLE BENCHMARK")
    print("=" * 78)
    print()

    tracemalloc.start()
    t_start_total = time.perf_counter()

    client = TestClient(app)
    manager = AttentionManager()
    manager.reset()

    # Define 10 controlled desktop notification lifecycle tests
    scenarios = [
        {"id": "Test 1", "name": "Immediate Event Dispatched for Native Notification"},
        {"id": "Test 2", "name": "Native Notification Delivery Confirmed (POST Delivered)"},
        {"id": "Test 3", "name": "Duplicate Delivery Confirmation Idempotency"},
        {"id": "Test 4", "name": "Native Notification Failure Recorded (POST Failed)"},
        {"id": "Test 5", "name": "Acknowledge Lifecycle Transition After Delivery"},
        {"id": "Test 6", "name": "Dismiss Lifecycle Transition After Delivery"},
        {"id": "Test 7", "name": "Quiet Mode Suppresses Non-Critical Alerts"},
        {"id": "Test 8", "name": "Quiet Mode Overridden by Critical Events"},
        {"id": "Test 9", "name": "Duplicate Utterance Suppressed During Cooldown"},
        {"id": "Test 10", "name": "Notification Telemetry & Health Reporting"},
    ]

    results = []

    # --- Test 1: Immediate Event Dispatched for Native Notification ---
    t_task = ExtractedTask(
        task_id="t_phase6_1",
        title="Deploy Hotfix to Production",
        description="Deploy critical patch before EOD",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="today",
        status=TaskStatus.ASSIGNED,
        confidence=0.95,
        evidence_segment_ids=["seg_hotfix"],
    )
    ev1 = manager.process_task_event(t_task, current_time=1000.0)
    pass1 = (
        ev1.priority == PriorityLevel.CRITICAL
        and ev1.notification_recommendation == NotificationRecommendation.IMMEDIATE
        and ev1.notification_status == NotificationStatus.RECOMMENDED
        and ev1.delivered_at is None
    )
    results.append({"id": "Test 1", "name": scenarios[0]["name"], "passed": pass1, "status": ev1.notification_status.value})

    # --- Test 2: Native Notification Delivery Confirmed ---
    deliv_ev1 = manager.record_notification_delivered(ev1.attention_event_id, native_id=101, current_time=1002.0)
    pass2 = (
        deliv_ev1 is not None
        and deliv_ev1.notification_status == NotificationStatus.NOTIFIED
        and deliv_ev1.delivered_at == 1002.0
        and deliv_ev1.native_notification_id == 101
    )
    results.append({"id": "Test 2", "name": scenarios[1]["name"], "passed": pass2, "status": deliv_ev1.notification_status.value if deliv_ev1 else "None"})

    # --- Test 3: Duplicate Delivery Confirmation Idempotency ---
    repeat_deliv = manager.record_notification_delivered(ev1.attention_event_id, native_id=101, current_time=1005.0)
    pass3 = (
        repeat_deliv is not None
        and repeat_deliv.notification_status == NotificationStatus.NOTIFIED
        and repeat_deliv.delivered_at == 1002.0  # Preserves initial timestamp
    )
    results.append({"id": "Test 3", "name": scenarios[2]["name"], "passed": pass3, "status": repeat_deliv.notification_status.value if repeat_deliv else "None"})

    # --- Test 4: Native Notification Failure Recorded ---
    q_fail = ExtractedQuestion(
        question_id="q_phase6_fail",
        text="Can you review the pull request?",
        speaker_id="speaker_2",
        speaker_name="Bob",
        addressee=Addressee(type=AddresseeType.USER, display_name="You"),
        question_type=QuestionType.DIRECT_TO_USER,
        requires_response=True,
        is_answered=False,
        evidence_segment_ids=["seg_pr"],
    )
    ev_fail = manager.process_question_event(q_fail, current_time=1010.0)
    failed_ev = manager.record_notification_failed(ev_fail.attention_event_id, error="Windows Action Center notification disabled by user", current_time=1011.0)
    pass4 = (
        failed_ev is not None
        and failed_ev.notification_status == NotificationStatus.FAILED
        and failed_ev.delivery_error == "Windows Action Center notification disabled by user"
        and failed_ev.delivered_at is None
    )
    results.append({"id": "Test 4", "name": scenarios[3]["name"], "passed": pass4, "status": failed_ev.notification_status.value if failed_ev else "None"})

    # --- Test 5: Acknowledge Lifecycle Transition After Delivery ---
    ack_ev = manager.acknowledge_event(ev1.attention_event_id, current_time=1020.0)
    pass5 = (
        ack_ev is not None
        and ack_ev.notification_status == NotificationStatus.ACKNOWLEDGED
        and ack_ev.acknowledged is True
    )
    results.append({"id": "Test 5", "name": scenarios[4]["name"], "passed": pass5, "status": ack_ev.notification_status.value if ack_ev else "None"})

    # --- Test 6: Dismiss Lifecycle Transition After Delivery ---
    t_dism = ExtractedTask(
        task_id="t_phase6_dism",
        title="Check Server Logs",
        description="Routine log check",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        status=TaskStatus.ASSIGNED,
        confidence=0.85,
        evidence_segment_ids=["seg_log"],
    )
    ev_dism = manager.process_task_event(t_dism, current_time=1030.0)
    manager.record_notification_delivered(ev_dism.attention_event_id, native_id=102, current_time=1031.0)
    dism_ev = manager.dismiss_event(ev_dism.attention_event_id, current_time=1035.0)
    pass6 = (
        dism_ev is not None
        and dism_ev.notification_status == NotificationStatus.DISMISSED
    )
    results.append({"id": "Test 6", "name": scenarios[5]["name"], "passed": pass6, "status": dism_ev.notification_status.value if dism_ev else "None"})

    # --- Test 7: Quiet Mode Suppresses Non-Critical Alerts ---
    manager.update_preferences(AttentionPreferences(quiet_mode=True, quiet_mode_override_critical=True))
    t_quiet = ExtractedTask(
        task_id="t_phase6_quiet",
        title="Optional UI Polish",
        description="Refactor button padding",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_2",
        assigned_by_name="Bob",
        status=TaskStatus.ASSIGNED,
        confidence=0.8,
        evidence_segment_ids=["seg_polish"],
    )
    ev_quiet = manager.process_task_event(t_quiet, current_time=1040.0)
    pass7 = (
        ev_quiet.notification_recommendation == NotificationRecommendation.SILENT
    )
    results.append({"id": "Test 7", "name": scenarios[6]["name"], "passed": pass7, "status": ev_quiet.notification_recommendation.value})

    # --- Test 8: Quiet Mode Overridden by Critical Events ---
    t_crit_override = ExtractedTask(
        task_id="t_phase6_override",
        title="Immediate System Outage",
        description="Database connection pool exhausted",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="immediately",
        status=TaskStatus.ASSIGNED,
        confidence=0.98,
        evidence_segment_ids=["seg_outage"],
    )
    ev_override = manager.process_task_event(t_crit_override, current_time=1050.0)
    pass8 = (
        ev_override.priority == PriorityLevel.CRITICAL
        and ev_override.notification_recommendation == NotificationRecommendation.IMMEDIATE
    )
    results.append({"id": "Test 8", "name": scenarios[7]["name"], "passed": pass8, "status": ev_override.notification_recommendation.value})

    # Restore quiet mode
    manager.update_preferences(AttentionPreferences(quiet_mode=False))

    # --- Test 9: Duplicate Utterance Suppressed During Cooldown ---
    ev_dup_1 = manager.process_task_event(t_crit_override, current_time=1060.0)
    ev_dup_2 = manager.process_task_event(t_crit_override, current_time=1065.0)
    pass9 = (
        ev_dup_2.notification_recommendation == NotificationRecommendation.SUPPRESS
        and ev_dup_2.notification_status == NotificationStatus.SUPPRESSED
    )
    results.append({"id": "Test 9", "name": scenarios[8]["name"], "passed": pass9, "status": ev_dup_2.notification_status.value})

    # --- Test 10: Notification Telemetry & Health Reporting ---
    telemetry = manager.get_notification_status()
    pass10 = (
        telemetry.active is True
        and telemetry.total_delivered >= 2
        and telemetry.total_failed >= 1
    )
    results.append({"id": "Test 10", "name": scenarios[9]["name"], "passed": pass10, "status": f"Delivered: {telemetry.total_delivered}, Failed: {telemetry.total_failed}"})

    # Print Results Table
    total = len(results)
    passed = sum(1 for r in results if r["passed"])

    print(f"{'#':<8} {'Lifecycle Test':<54} {'Status':<10}")
    print("-" * 78)
    for r in results:
        res_str = "PASS" if r["passed"] else "FAIL"
        print(f"{r['id']:<8} {r['name']:<54} {res_str:<10}")
    print("-" * 78)
    print()

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    elapsed = (time.perf_counter() - t_start_total) * 1000.0

    print("Phase 6 Telemetry:")
    print(f" [+] Lifecycle Tests Passed:   {passed} / {total} ({passed/total*100:.1f}%)")
    print(f" [+] Total Execution Duration: {elapsed:.2f} ms")
    print(f" [+] Peak Memory Footprint:    {peak_mem / 1024:.1f} KB")
    print()

    if passed == total:
        print("ALL PHASE 6 NOTIFICATION & HUD LIFECYCLE TESTS PASSED!")
        return 0
    else:
        print(f"FAILED: {total - passed} tests failed.")
        return 1


if __name__ == "__main__":
    sys.exit(run_notification_verification())


"""Controlled attention detection and prioritization benchmark testing 14 scenarios."""

import os
import sys
import time
import tracemalloc

# Ensure backend root is on sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.attention.attention_manager import AttentionManager
from app.attention.models import (
    AttentionEventType,
    AttentionPreferences,
    NotificationRecommendation,
    NotificationStatus,
    PriorityLevel,
)
from app.diarization.models import Speaker
from app.diarization.speaker_manager import SpeakerManager
from app.intelligence.intelligence_manager import IntelligenceManager
from app.intelligence.models import (
    Addressee,
    AddresseeType,
    ExtractedQuestion,
    ExtractedTask,
    IntentCategory,
    QuestionType,
    TaskStatus,
    UserProfileConfig,
)
from app.transcription.models import TranscriptSegment


def run_attention_benchmark():
    print("=" * 78)
    print("CALLRIZER - PHASE 5: ATTENTION DETECTION & PRIORITIZATION BENCHMARK")
    print("=" * 78)
    print()

    tracemalloc.start()
    t_start_total = time.perf_counter()

    # 1. Initialize Intelligence & Attention Managers
    print("[1/3] Initializing Context, Speakers & Attention Engines...")
    speaker_manager = SpeakerManager()
    speaker_manager.rename_speaker("user", "You")

    # Mock speaker clustering embeddings
    import numpy as np
    v1 = np.zeros(512, dtype=np.float32); v1[0] = 1.0
    v2 = np.zeros(512, dtype=np.float32); v2[10] = 1.0
    speaker_manager._clustering.predict_or_create(v1, duration=1.0)
    speaker_manager._clustering.predict_or_create(v2, duration=1.0)
    speaker_manager.rename_speaker("speaker_1", "Alice")
    speaker_manager.rename_speaker("speaker_2", "Bob")

    user_profile = UserProfileConfig(
        preferred_name="Raghav",
        aliases=["Raghav", "Host", "Krishna"],
        local_speaker_id="user",
    )
    intel = IntelligenceManager(speaker_manager=speaker_manager, user_profile=user_profile)
    attention = AttentionManager()
    intel.set_attention_manager(attention)

    print(f" [+] User identity: preferred_name='{user_profile.preferred_name}' (aliases: {user_profile.aliases})")
    print(f" [+] Default cooldown: {attention.preferences.cooldown_seconds}s")
    print()

    # 2. Execute the 14 Benchmark Scenarios
    print("[2/3] Executing 14 Controlled Scenarios...")
    print("-" * 78)

    scenario_results = []
    latencies = []
    simulated_clock = 1000.0

    # Helper for segment creation
    def make_seg(text: str, speaker_id: str, seg_id: str, source: str = "system_audio") -> TranscriptSegment:
        speaker_name = "You" if speaker_id == "user" else ("Alice" if speaker_id == "speaker_1" else "Bob")
        return TranscriptSegment(
            id=seg_id,
            text=text,
            source=source,
            start_time=1.0,
            end_time=3.0,
            created_at=time.time(),
            duration=2.0,
            speaker_id=speaker_id,
            speaker_display_name=speaker_name,
            confidence=0.95,
            status="final",
        )

    # --- Scenario 1: Explicit direct question to user ---
    t0 = time.perf_counter()
    seg1 = make_seg("Raghav, can you prepare the quarterly presentation?", "speaker_1", "seg_s1")
    res1 = intel.process_segment(seg1)
    ev1 = res1.get("attention_event")
    lat1 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat1)
    pass1 = (
        ev1 is not None
        and ev1.priority in (PriorityLevel.HIGH, PriorityLevel.CRITICAL)
        and ev1.notification_recommendation == NotificationRecommendation.IMMEDIATE
        and ev1.requires_attention is True
    )
    scenario_results.append({
        "id": "Scenario 1",
        "name": "Explicit direct question to user",
        "passed": pass1,
        "priority": ev1.priority.value if ev1 else "None",
        "recommendation": ev1.notification_recommendation.value if ev1 else "None",
        "requires_attention": ev1.requires_attention if ev1 else False,
        "latency_ms": lat1,
    })

    # --- Scenario 2: Explicit task assignment to user ---
    t0 = time.perf_counter()
    seg2 = make_seg("Raghav, please finish the client proposal by today.", "speaker_1", "seg_s2")
    res2 = intel.process_segment(seg2)
    ev2 = res2.get("attention_event")
    lat2 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat2)
    pass2 = (
        ev2 is not None
        and ev2.priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH)
        and ev2.notification_recommendation == NotificationRecommendation.IMMEDIATE
        and ev2.requires_attention is True
    )
    scenario_results.append({
        "id": "Scenario 2",
        "name": "Explicit task assignment to user",
        "passed": pass2,
        "priority": ev2.priority.value if ev2 else "None",
        "recommendation": ev2.notification_recommendation.value if ev2 else "None",
        "requires_attention": ev2.requires_attention if ev2 else False,
        "latency_ms": lat2,
    })

    # --- Scenario 3: Task assigned to another speaker ---
    t0 = time.perf_counter()
    seg3 = make_seg("Bob, please check the database migration scripts.", "speaker_1", "seg_s3")
    res3 = intel.process_segment(seg3)
    ev3 = res3.get("attention_event")
    lat3 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat3)
    pass3 = (
        ev3 is not None
        and ev3.priority == PriorityLevel.LOW
        and ev3.notification_recommendation == NotificationRecommendation.SILENT
        and ev3.requires_attention is False
    )
    scenario_results.append({
        "id": "Scenario 3",
        "name": "Task assigned to another speaker",
        "passed": pass3,
        "priority": ev3.priority.value if ev3 else "None",
        "recommendation": ev3.notification_recommendation.value if ev3 else "None",
        "requires_attention": ev3.requires_attention if ev3 else False,
        "latency_ms": lat3,
    })

    # --- Scenario 4: General group discussion ---
    t0 = time.perf_counter()
    seg4 = make_seg("The marketing team achieved record impressions last week.", "speaker_2", "seg_s4")
    res4 = intel.process_segment(seg4)
    ev4 = res4.get("attention_event")
    lat4 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat4)
    # No direct task or question, or passive observation
    pass4 = (ev4 is None) or (ev4.priority == PriorityLevel.LOW and ev4.notification_recommendation == NotificationRecommendation.SILENT)
    scenario_results.append({
        "id": "Scenario 4",
        "name": "General group discussion",
        "passed": pass4,
        "priority": ev4.priority.value if ev4 else "None (Filtered)",
        "recommendation": ev4.notification_recommendation.value if ev4 else "None",
        "requires_attention": ev4.requires_attention if ev4 else False,
        "latency_ms": lat4,
    })

    # --- Scenario 5: Rhetorical question ---
    t0 = time.perf_counter()
    q_rhet = ExtractedQuestion(
        question_id="q_rhet",
        text="Who knows what tomorrow will bring?",
        speaker_id="speaker_1",
        speaker_name="Alice",
        addressee=Addressee(type=AddresseeType.UNKNOWN, display_name="Unknown"),
        question_type=QuestionType.RHETORICAL,
        requires_response=False,
        is_answered=False,
        evidence_segment_ids=["seg_bench"],
    )
    ev5 = attention.process_question_event(q_rhet, current_time=simulated_clock)
    lat5 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat5)
    pass5 = (
        ev5.priority == PriorityLevel.LOW
        and ev5.notification_recommendation in (NotificationRecommendation.SUPPRESS, NotificationRecommendation.SILENT)
        and ev5.requires_attention is False
    )
    scenario_results.append({
        "id": "Scenario 5",
        "name": "Rhetorical question",
        "passed": pass5,
        "priority": ev5.priority.value,
        "recommendation": ev5.notification_recommendation.value,
        "requires_attention": ev5.requires_attention,
        "latency_ms": lat5,
    })

    # --- Scenario 6: Ambiguous assignment ---
    t0 = time.perf_counter()
    t_amb = ExtractedTask(
        task_id="t_amb",
        title="Check system logs",
        description="Maybe someone should check the system logs later",
        assigned_to=Addressee(type=AddresseeType.UNKNOWN, display_name="Unknown"),
        assigned_by="speaker_2",
        assigned_by_name="Bob",
        status=TaskStatus.UNCERTAIN,
        confidence=0.5,
        evidence_segment_ids=["seg_bench"],
    )
    ev6 = attention.process_task_event(t_amb, current_time=simulated_clock)
    lat6 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat6)
    pass6 = (
        ev6.priority in (PriorityLevel.MEDIUM, PriorityLevel.LOW)
        and ev6.priority != PriorityLevel.CRITICAL
        and ev6.priority != PriorityLevel.HIGH
        and ev6.requires_attention is False
    )
    scenario_results.append({
        "id": "Scenario 6",
        "name": "Ambiguous assignment",
        "passed": pass6,
        "priority": ev6.priority.value,
        "recommendation": ev6.notification_recommendation.value,
        "requires_attention": ev6.requires_attention,
        "latency_ms": lat6,
    })

    # --- Scenario 7: Unanswered question repeated three times ---
    t0 = time.perf_counter()
    q_rep = ExtractedQuestion(
        question_id="q_repeat_test",
        text="Raghav, did you get my email?",
        speaker_id="speaker_1",
        speaker_name="Alice",
        addressee=Addressee(type=AddresseeType.USER, display_name="You"),
        question_type=QuestionType.DIRECT_TO_USER,
        requires_response=True,
        is_answered=False,
        evidence_segment_ids=["seg_bench"],
    )
    # Utterance 1 at t = 1010s
    ev7_1 = attention.process_question_event(q_rep, current_time=1010.0)
    # Utterance 2 at t = 1015s (within 30s cooldown)
    ev7_2 = attention.process_question_event(q_rep, current_time=1015.0)
    # Utterance 3 at t = 1025s (within 30s cooldown)
    ev7_3 = attention.process_question_event(q_rep, current_time=1025.0)
    lat7 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat7)
    pass7 = (
        ev7_1.notification_recommendation == NotificationRecommendation.IMMEDIATE
        and ev7_2.notification_recommendation == NotificationRecommendation.SUPPRESS
        and ev7_3.notification_recommendation == NotificationRecommendation.SUPPRESS
        and ev7_2.notification_status == NotificationStatus.SUPPRESSED
        and ev7_3.notification_status == NotificationStatus.SUPPRESSED
    )
    scenario_results.append({
        "id": "Scenario 7",
        "name": "Unanswered question repeated three times",
        "passed": pass7,
        "priority": f"U1:{ev7_1.priority.value}, U2:{ev7_2.priority.value}",
        "recommendation": f"U1:{ev7_1.notification_recommendation.value}, U2:{ev7_2.notification_recommendation.value}, U3:{ev7_3.notification_recommendation.value}",
        "requires_attention": ev7_1.requires_attention,
        "latency_ms": lat7,
    })

    # --- Scenario 8: User answers a previously asked question ---
    t0 = time.perf_counter()
    q_answered = ExtractedQuestion(
        question_id=q_rep.question_id,
        text=q_rep.text,
        speaker_id=q_rep.speaker_id,
        speaker_name=q_rep.speaker_name,
        addressee=q_rep.addressee,
        question_type=QuestionType.DIRECT_TO_USER,
        requires_response=False,
        is_answered=True,
        answer_text="Yes, I reviewed it.",
        answering_speaker_id="user",
        evidence_segment_ids=["seg_bench"],
    )
    ev8 = attention.process_question_event(q_answered, current_time=1030.0)
    lat8 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat8)
    pass8 = (
        ev8.priority == PriorityLevel.LOW
        and ev8.requires_attention is False
        and ev8.notification_status == NotificationStatus.DISMISSED
    )
    scenario_results.append({
        "id": "Scenario 8",
        "name": "User answers a previously asked question",
        "passed": pass8,
        "priority": ev8.priority.value,
        "recommendation": ev8.notification_recommendation.value,
        "requires_attention": ev8.requires_attention,
        "latency_ms": lat8,
    })

    # --- Scenario 9: Deadline moved earlier ---
    t0 = time.perf_counter()
    t_deadline = ExtractedTask(
        task_id="t_dl_test",
        title="Deploy release v2",
        description="Deploy release v2 to production",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="by Friday",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["seg_bench"],
    )
    ev9_orig = attention.process_task_event(t_deadline, current_time=1100.0)
    # Deadline tightened to today (earlier)
    t_deadline_early = ExtractedTask(
        task_id="t_dl_test",
        title="Deploy release v2",
        description="Deploy release v2 to production",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="today",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["seg_bench"],
    )
    ev9 = attention.process_task_event(t_deadline_early, is_deadline_change=True, current_time=1110.0)
    lat9 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat9)
    pass9 = (
        ev9.priority in (PriorityLevel.CRITICAL, PriorityLevel.HIGH)
        and ev9.notification_recommendation == NotificationRecommendation.IMMEDIATE
        and "Deadline moved earlier" in ev9.notification_reason
    )
    scenario_results.append({
        "id": "Scenario 9",
        "name": "Deadline moved earlier",
        "passed": pass9,
        "priority": ev9.priority.value,
        "recommendation": ev9.notification_recommendation.value,
        "requires_attention": ev9.requires_attention,
        "latency_ms": lat9,
    })

    # --- Scenario 10: Deadline moved later ---
    t0 = time.perf_counter()
    t_dl_later = ExtractedTask(
        task_id="t_dl_test_later",
        title="Draft documentation",
        description="Write user guide",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="today",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["seg_bench"],
    )
    attention.process_task_event(t_dl_later, current_time=1200.0)
    t_dl_delayed = ExtractedTask(
        task_id="t_dl_test_later",
        title="Draft documentation",
        description="Write user guide",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="next week",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["seg_bench"],
    )
    ev10 = attention.process_task_event(t_dl_delayed, is_deadline_change=True, current_time=1210.0)
    lat10 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat10)
    # Moved later has lower score than moved earlier, and does not have "Deadline moved earlier" reason
    pass10 = ("Deadline moved earlier" not in ev10.notification_reason) and (ev10.score < ev9.score)
    scenario_results.append({
        "id": "Scenario 10",
        "name": "Deadline moved later",
        "passed": pass10,
        "priority": ev10.priority.value,
        "recommendation": ev10.notification_recommendation.value,
        "requires_attention": ev10.requires_attention,
        "latency_ms": lat10,
    })

    # --- Scenario 11: High-priority event escalated ---
    t0 = time.perf_counter()
    t_esc = ExtractedTask(
        task_id="t_esc_vuln",
        title="Fix vulnerability",
        description="Patch CVE-2026",
        assigned_to=Addressee(type=AddresseeType.UNKNOWN, display_name="Team"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        status=TaskStatus.PROPOSED,
        confidence=0.7,
        evidence_segment_ids=["seg_bench"],
    )
    ev11_init = attention.process_task_event(t_esc, current_time=1300.0)
    # Escalated directly to Raghav with immediate deadline
    t_esc_urgent = ExtractedTask(
        task_id="t_esc_vuln",
        title="Fix vulnerability",
        description="Patch CVE-2026 immediately",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        deadline_text="immediately",
        status=TaskStatus.ASSIGNED,
        confidence=0.95,
        evidence_segment_ids=["seg_bench"],
    )
    ev11 = attention.process_task_event(t_esc_urgent, current_time=1310.0)
    lat11 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat11)
    pass11 = (
        ev11.score > ev11_init.score
        and ev11.priority == PriorityLevel.CRITICAL
        and ev11.notification_recommendation == NotificationRecommendation.IMMEDIATE
    )
    scenario_results.append({
        "id": "Scenario 11",
        "name": "High-priority event escalated",
        "passed": pass11,
        "priority": f"Initial:{ev11_init.priority.value} -> Escalated:{ev11.priority.value}",
        "recommendation": ev11.notification_recommendation.value,
        "requires_attention": ev11.requires_attention,
        "latency_ms": lat11,
    })

    # --- Scenario 12: Duplicate event after acknowledgement ---
    t0 = time.perf_counter()
    t_ack = ExtractedTask(
        task_id="t_ack_test",
        title="Send monthly invoice",
        description="Send invoice to customer",
        assigned_to=Addressee(type=AddresseeType.USER, display_name="You"),
        assigned_by="speaker_1",
        assigned_by_name="Alice",
        status=TaskStatus.ASSIGNED,
        confidence=0.9,
        evidence_segment_ids=["seg_bench"],
    )
    ev12 = attention.process_task_event(t_ack, current_time=1400.0)
    # User acknowledges alert
    attention.acknowledge_event(ev12.attention_event_id, current_time=1405.0)
    # Same task repeated at t = 1415s (within cooldown, already acknowledged)
    ev12_rep = attention.process_task_event(t_ack, current_time=1415.0)
    lat12 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat12)
    pass12 = (
        ev12_rep.notification_recommendation == NotificationRecommendation.SUPPRESS
        and ev12_rep.notification_status == NotificationStatus.SUPPRESSED
    )
    scenario_results.append({
        "id": "Scenario 12",
        "name": "Duplicate event after acknowledgement",
        "passed": pass12,
        "priority": ev12_rep.priority.value,
        "recommendation": ev12_rep.notification_recommendation.value,
        "requires_attention": ev12_rep.requires_attention,
        "latency_ms": lat12,
    })

    # --- Scenario 13: Multiple events grouped into a digest ---
    t0 = time.perf_counter()
    attention.update_preferences(AttentionPreferences(enable_digest_mode=True))
    t_digest = ExtractedTask(
        task_id="t_digest_test",
        title="Update team wiki",
        description="Add notes to wiki",
        assigned_to=Addressee(type=AddresseeType.GROUP, display_name="Group"),
        assigned_by="speaker_2",
        assigned_by_name="Bob",
        status=TaskStatus.PROPOSED,
        confidence=0.7,
        evidence_segment_ids=["seg_bench"],
    )
    ev13 = attention.process_task_event(t_digest, current_time=1500.0)
    lat13 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat13)
    pass13 = (
        ev13.notification_recommendation == NotificationRecommendation.DIGEST
        and ev13.notification_status == NotificationStatus.DIGESTED
    )
    scenario_results.append({
        "id": "Scenario 13",
        "name": "Multiple events grouped into a digest",
        "passed": pass13,
        "priority": ev13.priority.value,
        "recommendation": ev13.notification_recommendation.value,
        "requires_attention": ev13.requires_attention,
        "latency_ms": lat13,
    })
    # Restore normal digest mode
    attention.update_preferences(AttentionPreferences(enable_digest_mode=False))

    # --- Scenario 14: User disables a notification category ---
    t0 = time.perf_counter()
    attention.update_preferences(AttentionPreferences(alert_on_direct_questions=False))
    q_disabled = ExtractedQuestion(
        question_id="q_dis_test",
        text="Raghav, did you finish testing?",
        speaker_id="speaker_1",
        speaker_name="Alice",
        addressee=Addressee(type=AddresseeType.USER, display_name="You"),
        question_type=QuestionType.DIRECT_TO_USER,
        requires_response=True,
        is_answered=False,
        evidence_segment_ids=["seg_bench"],
    )
    ev14 = attention.process_question_event(q_disabled, current_time=1600.0)
    lat14 = (time.perf_counter() - t0) * 1000.0
    latencies.append(lat14)
    pass14 = (
        ev14.notification_recommendation == NotificationRecommendation.SILENT
    )
    scenario_results.append({
        "id": "Scenario 14",
        "name": "User disables a notification category",
        "passed": pass14,
        "priority": ev14.priority.value,
        "recommendation": ev14.notification_recommendation.value,
        "requires_attention": ev14.requires_attention,
        "latency_ms": lat14,
    })
    # Restore preferences
    attention.update_preferences(AttentionPreferences())

    # 3. Print Tabular Results & Statistics
    total_scenarios = len(scenario_results)
    passed_count = sum(1 for r in scenario_results if r["passed"])
    failed_count = total_scenarios - passed_count

    print(f"{'#':<4} {'Scenario Name':<42} {'Priority':<24} {'Recommendation':<26} {'Status':<6}")
    print("-" * 105)
    for i, r in enumerate(scenario_results, start=1):
        status_str = "PASS" if r["passed"] else "FAIL"
        print(f"{i:<4} {r['name']:<42} {r['priority']:<24} {r['recommendation']:<26} {status_str:<6}")

    print("-" * 105)
    print()

    # Calculate False Positive & False Negative Rates
    # True positives: Scenarios 1, 2, 7(U1), 9, 11 -> Must alert user (immediate)
    # True negatives: Scenarios 3, 4, 5, 6, 7(U2,U3), 8, 12, 14 -> Must NOT interrupt user
    fp_count = 0
    fn_count = 0

    if not pass1 or not pass2 or not pass9 or not pass11:
        fn_count += 1
    if not pass3 or not pass4 or not pass5 or not pass6 or not pass8 or not pass12 or not pass14:
        fp_count += 1

    fp_rate = (fp_count / 7.0) * 100.0
    fn_rate = (fn_count / 5.0) * 100.0

    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    elapsed_total = (time.perf_counter() - t_start_total) * 1000.0
    avg_latency = sum(latencies) / len(latencies) if latencies else 0.0

    print("[3/3] Performance & Quality Metrics:")
    print(f" [+] Scenarios Evaluated:       {total_scenarios}")
    print(f" [+] Scenarios Passed:          {passed_count} / {total_scenarios} ({passed_count/total_scenarios*100:.1f}%)")
    print(f" [+] False-Positive Alert Rate: {fp_rate:.1f}%")
    print(f" [+] False-Negative Alert Rate: {fn_rate:.1f}%")
    print(f" [+] Average Processing Time:   {avg_latency:.2f} ms per event")
    print(f" [+] Total Benchmark Duration:  {elapsed_total:.2f} ms")
    print(f" [+] Memory Footprint:          Current: {current_mem / 1024:.1f} KB, Peak: {peak_mem / 1024:.1f} KB")
    print()

    if passed_count == total_scenarios:
        print("ALL 14 CONTROLLED ATTENTION SCENARIOS PASSED SUCCESSFULLY!")
        return 0
    else:
        print(f"BENCHMARK FAILED: {failed_count} scenarios did not meet expectations.")
        return 1


if __name__ == "__main__":
    sys.exit(run_attention_benchmark())

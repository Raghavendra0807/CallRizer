"""Controlled conversation intelligence verification testing 11 benchmark scenarios."""

import os
import sys
import time
import tracemalloc

# Ensure backend root is on sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.diarization.models import Speaker
from app.diarization.speaker_manager import SpeakerManager
from app.intelligence.intelligence_manager import IntelligenceManager
from app.intelligence.models import (
    AddresseeType,
    IntentCategory,
    QuestionType,
    TaskStatus,
    UserProfileConfig,
)
from app.transcription.models import TranscriptSegment


def run_benchmark():
    print("=" * 76)
    print("CALLRIZER - PHASE 4: CONVERSATION INTELLIGENCE BENCHMARK & VERIFICATION")
    print("=" * 76)
    print()

    tracemalloc.start()
    t_start_total = time.perf_counter()

    # 1. Initialize Intelligence Engine & Speakers
    print("[1/3] Initializing Context & Speaker Registry...")
    speaker_manager = SpeakerManager()
    speaker_manager.rename_speaker("user", "You")
    # Pre-seed Alice and Bob in clustering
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

    active_speakers = speaker_manager.get_speakers()
    print(f" [+] User identity: preferred_name='{user_profile.preferred_name}' (aliases: {user_profile.aliases})")
    print(f" [+] Active Session Speakers: {[(s.id, s.display_name) for s in active_speakers]}")
    print()

    # 2. Define the 11 Controlled Conversation Scenarios
    scenarios = [
        {
            "id": "Scenario 1",
            "name": "General discussion (No Task)",
            "speaker_id": "speaker_1",
            "speaker_name": "Alice",
            "source": "system_audio",
            "text": "The latest quarterly revenue numbers were quite strong across all departments.",
            "expected_intent": IntentCategory.GENERAL_DISCUSSION,
            "expect_task": False,
            "expect_question": False,
        },
        {
            "id": "Scenario 2",
            "name": "Direct question to user",
            "speaker_id": "speaker_1",
            "speaker_name": "Alice",
            "source": "system_audio",
            "text": "Raghav, what is the current latency on the WebSocket pipeline?",
            "expected_intent": IntentCategory.DIRECT_QUESTION_TO_USER,
            "expect_task": False,
            "expect_question": True,
            "expected_addressee": AddresseeType.USER,
            "expected_q_type": QuestionType.DIRECT_TO_USER,
            "expected_requires_response": True,
        },
        {
            "id": "Scenario 3",
            "name": "Question directed to another speaker",
            "speaker_id": "user",
            "speaker_name": "Raghav",
            "source": "microphone",
            "text": "Bob, can you check the server deployment status?",
            "expected_intent": IntentCategory.QUESTION,
            "expect_task": False,
            "expect_question": True,
            "expected_addressee": AddresseeType.SPECIFIC_SPEAKER,
            "expected_q_type": QuestionType.DIRECT_TO_OTHER,
            "expected_requires_response": False,
        },
        {
            "id": "Scenario 4",
            "name": "Explicit task assigned to user",
            "speaker_id": "speaker_1",
            "speaker_name": "Alice",
            "source": "system_audio",
            "text": "Raghav, please finish the security audit by Thursday.",
            "expected_intent": IntentCategory.TASK_ASSIGNMENT,
            "expect_task": True,
            "expected_addressee": AddresseeType.USER,
            "expected_task_status": TaskStatus.ASSIGNED,
            "expected_deadline_contains": "thursday",
        },
        {
            "id": "Scenario 5",
            "name": "Task assigned to another speaker",
            "speaker_id": "user",
            "speaker_name": "Raghav",
            "source": "microphone",
            "text": "Alice, can you prepare the slides for the client presentation?",
            "expected_intent": IntentCategory.TASK_ASSIGNMENT,
            "expect_task": True,
            "expected_addressee": AddresseeType.SPECIFIC_SPEAKER,
            "expected_task_status": TaskStatus.ASSIGNED,
        },
        {
            "id": "Scenario 6",
            "name": "Group-level responsibility",
            "speaker_id": "speaker_2",
            "speaker_name": "Bob",
            "source": "system_audio",
            "text": "We need to test the backup server by Friday.",
            "expected_intent": IntentCategory.TASK_ASSIGNMENT,
            "expect_task": True,
            "expected_addressee": AddresseeType.GROUP,
            "expected_task_status": TaskStatus.PROPOSED,
            "expected_deadline_contains": "friday",
        },
        {
            "id": "Scenario 7",
            "name": "Deadline mentioned separately",
            "speaker_id": "speaker_1",
            "speaker_name": "Alice",
            "source": "system_audio",
            "text": "The deadline for the client presentation is 5 PM.",
            "expected_intent": IntentCategory.DEADLINE_UPDATE,
            "expect_task": False,  # Should update existing presentation task, not create new
            "check_task_update": "presentation",
            "expected_deadline_contains": "5 pm",
        },
        {
            "id": "Scenario 8",
            "name": "Follow-up changing existing deadline",
            "speaker_id": "speaker_2",
            "speaker_name": "Bob",
            "source": "system_audio",
            "text": "Actually, push that audit deadline to Friday.",
            "expected_intent": IntentCategory.DEADLINE_UPDATE,
            "expect_task": False,  # Should update existing audit task
            "check_task_update": "audit",
            "expected_deadline_contains": "friday",
        },
        {
            "id": "Scenario 9",
            "name": "Rhetorical question",
            "speaker_id": "speaker_1",
            "speaker_name": "Alice",
            "source": "system_audio",
            "text": "Who wouldn't want faster inference speed on Windows?",
            "expected_intent": IntentCategory.QUESTION,
            "expect_task": False,
            "expect_question": True,
            "expected_q_type": QuestionType.RHETORICAL,
            "expected_requires_response": False,
        },
        {
            "id": "Scenario 10",
            "name": "Task accepted by the user",
            "speaker_id": "user",
            "speaker_name": "Raghav",
            "source": "microphone",
            "text": "Sure, I'll take care of the security audit.",
            "expected_intent": IntentCategory.COMMITMENT,
            "expect_task": False,  # Updates the audit task to ACCEPTED
            "check_task_update": "audit",
            "expected_task_status": TaskStatus.ACCEPTED,
        },
        {
            "id": "Scenario 11",
            "name": "Ambiguous statement (Must remain unresolved)",
            "speaker_id": "speaker_2",
            "speaker_name": "Bob",
            "source": "system_audio",
            "text": "Someone should probably check that thing eventually.",
            "expected_intent": IntentCategory.UNCLEAR,
            "expect_task": True,
            "expected_task_status": TaskStatus.UNCERTAIN,
            "expected_addressee": AddresseeType.UNKNOWN,
            "max_confidence": 0.50,
        },
    ]

    # 3. Execute Benchmarks
    print("[2/3] Executing 11 Controlled Scenarios...")
    print("-" * 76)
    print(f"{'#':<4} | {'Scenario':<34} | {'Latency':<8} | {'Status':<6} | Notes")
    print("-" * 76)

    passed_count = 0
    latencies = []

    for idx, sc in enumerate(scenarios, 1):
        seg = TranscriptSegment(
            id=f"seg_{idx}",
            text=sc["text"],
            source=sc["source"],
            start_time=float(idx * 2),
            end_time=float(idx * 2 + 1.8),
            created_at=time.time(),
            duration=1.8,
            speaker_id=sc["speaker_id"],
            speaker_display_name=sc["speaker_name"],
            confidence=0.96,
            status="final",
        )

        t0 = time.perf_counter()
        result = intel.process_segment(seg)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        latencies.append(elapsed_ms)

        intents = result["intents"]
        q = result["question"]
        task = result["task"]
        is_new = result["is_new_task"]

        # Validate scenario expectations
        passed = True
        notes = []

        # Check intent
        intent_labels = [i.label for i in intents]
        if sc["expected_intent"] not in intent_labels:
            passed = False
            notes.append(f"Intent mismatch: {intent_labels} != {sc['expected_intent']}")

        # Check task
        if sc.get("expect_task") and not task:
            passed = False
            notes.append("Expected new task, got None")
        elif not sc.get("expect_task") and task and is_new:
            passed = False
            notes.append("Unexpected new task created")

        if task:
            if "expected_addressee" in sc and task.assigned_to.type != sc["expected_addressee"]:
                passed = False
                notes.append(f"Addressee mismatch: {task.assigned_to.type} != {sc['expected_addressee']}")
            if "expected_task_status" in sc and task.status != sc["expected_task_status"]:
                passed = False
                notes.append(f"Task status mismatch: {task.status} != {sc['expected_task_status']}")
            if "expected_deadline_contains" in sc:
                dl = (task.deadline_text or "").lower()
                if sc["expected_deadline_contains"] not in dl:
                    passed = False
                    notes.append(f"Deadline mismatch: '{dl}' does not contain '{sc['expected_deadline_contains']}'")
            if "max_confidence" in sc and task.confidence > sc["max_confidence"]:
                passed = False
                notes.append(f"Confidence {task.confidence} exceeded max {sc['max_confidence']}")

        # Check question
        if sc.get("expect_question"):
            if not q:
                passed = False
                notes.append("Expected question, got None")
            else:
                if "expected_q_type" in sc and q.question_type != sc["expected_q_type"]:
                    passed = False
                    notes.append(f"Q type mismatch: {q.question_type} != {sc['expected_q_type']}")
                if "expected_requires_response" in sc and q.requires_response != sc["expected_requires_response"]:
                    passed = False
                    notes.append(f"Requires response mismatch: {q.requires_response} != {sc['expected_requires_response']}")

        # Check task update
        if "check_task_update" in sc:
            matching = intel.context.find_matching_task([sc["check_task_update"]])
            if not matching:
                passed = False
                notes.append(f"Failed to find matching updated task for '{sc['check_task_update']}'")
            else:
                if "expected_deadline_contains" in sc:
                    dl = (matching.deadline_text or "").lower()
                    if sc["expected_deadline_contains"] not in dl:
                        passed = False
                        notes.append(f"Updated deadline mismatch: '{dl}'")
                if "expected_task_status" in sc and matching.status != sc["expected_task_status"]:
                    passed = False
                    notes.append(f"Updated status mismatch: {matching.status}")

        status_str = "[OK]" if passed else "[FAIL]"
        if passed:
            passed_count += 1
            note_str = f"Intent: {intents[0].label.value}"
            if task:
                note_str += f" | Task: '{task.title[:18]}' -> {task.assigned_to.display_name}"
            elif q:
                note_str += f" | Q: {q.question_type.value} (respond={q.requires_response})"
        else:
            note_str = " | ".join(notes)

        print(f"{sc['id']:<4} | {sc['name']:<34} | {elapsed_ms:>5.2f} ms | {status_str:<6} | {note_str}")

    print("-" * 76)
    print()

    # 4. Summary & Performance Metrics
    current_mem, peak_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    avg_lat = sum(latencies) / len(latencies)
    total_time = (time.perf_counter() - t_start_total) * 1000.0

    print("[3/3] Final Benchmark Summary & Hardware Telemetry:")
    print(f" [+] Scenarios Passed: {passed_count}/{len(scenarios)} ({passed_count/len(scenarios)*100:.1f}%)")
    print(f" [+] Average Processing Latency: {avg_lat:.2f} ms / segment")
    print(f" [+] Max Latency: {max(latencies):.2f} ms")
    print(f" [+] Total Benchmark Execution Time: {total_time:.1f} ms")
    print(f" [+] Peak Memory Footprint: {peak_mem / 1024:.1f} KB")
    print()

    status_resp = intel.get_status()
    print("Session Context Snapshot:")
    print(f" - Active Tasks: {status_resp.active_tasks} (Total: {status_resp.total_tasks})")
    print(f" - Open Questions: {status_resp.unanswered_questions} (Total: {status_resp.total_questions})")
    print(f" - Active Discussion Topics: {status_resp.active_topics}")
    print()

    print("=" * 76)
    if passed_count == len(scenarios):
        print("PHASE 4 CONVERSATION INTELLIGENCE VERIFICATION SUCCESSFUL! [ALL PASSED]")
    else:
        print(f"VERIFICATION COMPLETED WITH {len(scenarios) - passed_count} FAILURES.")
    print("=" * 76)


if __name__ == "__main__":
    run_benchmark()

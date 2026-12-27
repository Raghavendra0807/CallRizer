"""Standalone hardware and algorithmic verification for Callrizer Phase 3 Speaker Diarization."""

import sys
import os
import time
import wave
import numpy as np

# Ensure backend root is on sys.path
backend_dir = os.path.dirname(os.path.abspath(__file__))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.diarization.embedding_engine import SpeakerEmbeddingEngine, compute_fbank
from app.diarization.clustering import OnlineSpeakerClustering
from app.diarization.speaker_manager import SpeakerManager
from app.transcription.models import SpeechSegment, TranscriptionSource


def run_verification():
    print("=" * 72)
    print("CALLRIZER - PHASE 3: SPEAKER DIARIZATION & ATTRIBUTION VERIFICATION")
    print("=" * 72)
    print()

    # 1. Check Model & Engine Initialization
    print("[1/5] Initializing CAM++ ONNX Speaker Embedding Engine...")
    t0 = time.perf_counter()
    engine = SpeakerEmbeddingEngine()
    init_ms = (time.perf_counter() - t0) * 1000.0

    if not engine.is_available:
        print("[-] FAILED: CAM++ ONNX model could not be loaded.")
        sys.exit(1)

    print(f" [+] ONNX Runtime initialized in {init_ms:.1f} ms")
    print(" [+] Architecture: 80-mel Kaldi filterbank + CAM++ VoxCeleb (512-dim L2-normalized)")
    print()

    # 2. Load Two-Speaker Reference Audio
    print("[2/5] Loading multi-speaker audio recording (1-two-speakers-en.wav)...")
    from huggingface_hub import hf_hub_download
    wav_path = hf_hub_download(
        repo_id="csukuangfj/speaker-embedding-models",
        filename="1-two-speakers-en.wav",
        local_files_only=True,
    )

    with wave.open(wav_path, "rb") as wf:
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        pcm_bytes = wf.readframes(n_frames)
        audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0

    total_duration = len(audio) / float(sr)
    print(f" [+] Audio loaded: {total_duration:.1f}s at {sr} Hz ({len(audio)} samples)")
    print()

    # 3. Extract Distinct Utterances and Compute Cross-Speaker Distance Matrix
    print("[3/5] Extracting embeddings and testing speaker discrimination matrix...")

    # Utterances:
    # Speaker 1: Seg 1 (1.0-3.5s) & Seg 2 (4.2-6.4s)
    # Speaker 2: Seg 3 (9.1-11.3s) & Seg 4 (12.1-14.4s)
    utterances = [
        {"id": "Turn 1 (Spk A)", "text": "A pencil with black lead writes best.", "start": 1.0, "end": 3.5, "speaker": "A"},
        {"id": "Turn 2 (Spk A)", "text": "The lamp shone with a steady green flame.", "start": 4.2, "end": 6.4, "speaker": "A"},
        {"id": "Turn 3 (Spk B)", "text": "Clothes and lodging are free to new men.", "start": 9.1, "end": 11.3, "speaker": "B"},
        {"id": "Turn 4 (Spk B)", "text": "The glow deepened in the eyes of the sweet girl.", "start": 12.1, "end": 14.4, "speaker": "B"},
    ]

    embs = []
    latencies = []
    for u in utterances:
        start_samp = int(u["start"] * sr)
        end_samp = int(u["end"] * sr)
        slice_audio = audio[start_samp:end_samp]

        t_inf_start = time.perf_counter()
        emb = engine.extract_embedding(slice_audio, sample_rate=sr)
        inf_ms = (time.perf_counter() - t_inf_start) * 1000.0
        latencies.append(inf_ms)
        embs.append(emb)

        print(f" [+] Extracted {u['id']}: duration={u['end']-u['start']:.1f}s | inference={inf_ms:.1f}ms")

    avg_inf = sum(latencies) / len(latencies)
    print(f" [+] Average embedding inference latency: {avg_inf:.1f} ms / utterance")
    print()

    # Cosine similarity matrix
    print("Speaker Pairwise Cosine Similarity Matrix:")
    print("---------------------------------------------------------------")
    print(f"{'Utterance':<20} | {'Turn 1 (A)':<10} | {'Turn 2 (A)':<10} | {'Turn 3 (B)':<10} | {'Turn 4 (B)':<10}")
    print("---------------------------------------------------------------")
    for i in range(len(utterances)):
        row = [f"{utterances[i]['id']:<20}"]
        for j in range(len(utterances)):
            sim = float(np.dot(embs[i], embs[j]))
            row.append(f"{sim:.3f}")
        print(" | ".join(row))
    print("---------------------------------------------------------------")

    sim_same_a = float(np.dot(embs[0], embs[1]))
    sim_same_b = float(np.dot(embs[2], embs[3]))
    sim_diff = float(np.dot(embs[0], embs[2]))

    print(f" [+] Same-speaker similarity (A1 vs A2): {sim_same_a:.3f} (Expected > 0.52)")
    print(f" [+] Same-speaker similarity (B1 vs B2): {sim_same_b:.3f} (Expected > 0.52)")
    print(f" [+] Cross-speaker similarity (A1 vs B1): {sim_diff:.3f} (Expected < 0.52)")

    assert sim_same_a >= 0.52, f"Same speaker similarity {sim_same_a:.3f} below threshold!"
    assert sim_same_b >= 0.52, f"Same speaker similarity {sim_same_b:.3f} below threshold!"
    assert sim_diff < 0.52, f"Cross speaker similarity {sim_diff:.3f} above threshold!"
    print(" [OK] Cosine similarity separation verified: Clear margin between same and cross speakers!")
    print()

    # 4. Multi-Turn Interleaved Conversation Simulation
    print("[4/5] Simulating alternating multi-participant conversation in real-time...")
    manager = SpeakerManager(embedding_engine=engine, similarity_threshold=0.52)

    # Interleaved turn sequence:
    # 1. Local User (Microphone) speaks
    # 2. Remote Participant A (System Audio) speaks
    # 3. Remote Participant B (System Audio) speaks
    # 4. Remote Participant A (System Audio) speaks again (re-identification)
    # 5. Remote Participant B (System Audio) speaks again (re-identification)
    test_stream = [
        ("local_user", "microphone", audio[int(0.5*sr):int(2.5*sr)], 0.5, 2.5),
        ("remote_A_1", "system_audio", audio[int(1.0*sr):int(3.5*sr)], 3.0, 5.5),
        ("remote_B_1", "system_audio", audio[int(9.1*sr):int(11.3*sr)], 6.0, 8.2),
        ("remote_A_2", "system_audio", audio[int(4.2*sr):int(6.4*sr)], 9.0, 11.2),
        ("remote_B_2", "system_audio", audio[int(12.1*sr):int(14.4*sr)], 12.0, 14.3),
    ]

    assignments = []
    for label, src, slice_pcm, t_start, t_end in test_stream:
        seg = SpeechSegment(
            audio=slice_pcm,
            source=src,
            start_time=t_start,
            end_time=t_end,
            sample_rate=sr,
        )
        spk_id, name, conf, status = manager.attribute_segment(seg)
        assignments.append((label, spk_id, name, conf, status))
        print(f" [+] Ingested [{src:^12}]: {label:<11} -> Assigned: {spk_id} ('{name}') [conf={conf:.2f}, status={status}]")

    # Assertions on clustering assignments
    assert assignments[0][1] == "user", "Local user stream not attributed to 'user'!"
    assert assignments[1][1] == "speaker_1", "Remote Speaker A not assigned 'speaker_1'!"
    assert assignments[2][1] == "speaker_2", "Remote Speaker B not assigned 'speaker_2'!"
    assert assignments[3][1] == "speaker_1", "Remote Speaker A second turn failed re-identification!"
    assert assignments[4][1] == "speaker_2", "Remote Speaker B second turn failed re-identification!"

    print(" [OK] Interleaved speaker attribution and re-identification verified 100%!")
    print()

    # 5. Interactive Speaker Renaming Test
    print("[5/5] Testing speaker registry renaming...")
    manager.rename_speaker("user", "Host (Krishna Rao)")
    manager.rename_speaker("speaker_1", "Alice (Product Manager)")
    manager.rename_speaker("speaker_2", "Bob (Lead Architect)")

    active_speakers = manager.get_speakers()
    print("Final Active Session Speaker Registry:")
    print("-------------------------------------------------------------------------")
    print(f"{'Speaker ID':<12} | {'Display Name':<25} | {'Turns':<6} | {'Total Duration'}")
    print("-------------------------------------------------------------------------")
    for s in active_speakers:
        print(f"{s.id:<12} | {s.display_name:<25} | {s.segment_count:<6} | {s.total_duration:.1f}s")
    print("-------------------------------------------------------------------------")

    status_resp = manager.get_status()
    print(f" [+] Total Active Speakers: {status_resp.total_speakers}")
    print(f" [+] Embedding Telemetry: {status_resp.metrics.total_embeddings_extracted} extracted, avg {status_resp.metrics.avg_inference_ms:.1f} ms")
    print()
    print("=" * 72)
    print("PHASE 3 SPEAKER DIARIZATION VERIFICATION SUCCESSFUL! [ALL CHECKS PASSED]")
    print("=" * 72)


if __name__ == "__main__":
    run_verification()


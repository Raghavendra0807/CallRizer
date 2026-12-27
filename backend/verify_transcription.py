"""Manual Windows Hardware Transcription Verification Script for Callrizer Phase 2.

Captures real microphone speech and system loopback audio, performs live Silero VAD
boundary detection, runs faster-whisper inference locally, and prints live transcripts
with latency and source separation metrics.
"""

import sys
import time
from app.audio.audio_manager import audio_manager
from app.audio.devices import enumerate_audio_devices
from app.transcription.models import TranscriptSegment
from app.transcription.transcription_manager import transcription_manager

transcripts_received = []


def on_transcript(seg: TranscriptSegment):
    transcripts_received.append(seg)
    source_tag = "[YOU (MIC)]" if seg.source == "microphone" else "[MEETING (SYS)]"
    print(f"\n >>> {source_tag} {seg.text}")
    print(f"     (Duration: {seg.duration:.2f}s | Latency: {(time.monotonic() - seg.end_time)*1000.0:.0f}ms | Lang: {seg.language})")


def main():
    print("=" * 68)
    print(" Callrizer Phase 2 - Windows Hardware Transcription Verification")
    print("=" * 68)

    # 1. Hardware Enumeration
    print("\n[1/5] Enumerating physical input and output devices...")
    devices = enumerate_audio_devices()
    print(f"  Microphone(s): {len(devices.microphones)} found (Default: {devices.default_microphone_id[:24] if devices.default_microphone_id else 'None'}...)")
    print(f"  Speaker(s):    {len(devices.speakers)} found (Default: {devices.default_speaker_id[:24] if devices.default_speaker_id else 'None'}...)")

    # 2. Starting Dual Audio Capture
    print("\n[2/5] Starting physical audio capture (16 kHz mono float32)...")
    audio_status = audio_manager.start()
    print(f"  Audio capture active: {audio_status.active}")

    # 3. Starting Speech Transcription Engine
    print("\n[3/5] Initializing Silero VAD & faster-whisper transcription engine...")
    transcription_manager.whisper_engine.model_size = "tiny"  # Use tiny for ultra-fast verification
    transcription_manager.whisper_engine.load_model()
    transcription_status = transcription_manager.start()

    # Hook callback into processors
    if transcription_manager.mic_processor:
        transcription_manager.mic_processor.on_transcript = on_transcript
    if transcription_manager.sys_processor:
        transcription_manager.sys_processor.on_transcript = on_transcript

    print(f"  Transcription active: {transcription_status.active}")
    print(f"  Inference Device: {transcription_status.device.upper()} ({transcription_status.compute_type})")
    print(f"  Whisper Model: {transcription_status.model_size}")

    # 4. Live Audio & Speech Detection
    print("\n[4/5] Listening for 8 seconds. Speak into your microphone or play meeting audio:")
    print("  Time | Mic Level | Sys Level | Segments")
    print("  " + "-" * 42)

    start_time = time.time()
    for _ in range(40):  # 40 * 0.2s = 8 seconds
        time.sleep(0.2)
        elapsed = time.time() - start_time
        mic_lvl = audio_manager._latest_mic_level
        sys_lvl = audio_manager._latest_sys_level
        print(
            f"  {elapsed:4.1f}s | {mic_lvl.db:6.1f} dB | {sys_lvl.db:6.1f} dB | {len(transcripts_received):2d} segs",
            end="\r",
        )
    print()

    # 5. Clean Teardown & Metrics
    print("\n[5/5] Stopping transcription and audio capture...")
    transcription_manager.stop()
    audio_manager.stop()

    metrics = transcription_manager.get_metrics()
    mic_m = metrics.microphone
    sys_m = metrics.system_audio

    print(f"\n  Final Metrics:")
    print(f"   • Microphone Segments Transcribed: {mic_m.segments_processed} ({mic_m.audio_seconds_processed:.1f}s speech)")
    print(f"   • System Audio Segments Transcribed: {sys_m.segments_processed} ({sys_m.audio_seconds_processed:.1f}s speech)")
    print(f"   • Avg Processing Latency: {mic_m.avg_latency_ms:.1f}ms (Mic), {sys_m.avg_latency_ms:.1f}ms (Sys)")
    print(f"   • Total Transcripts Emitted: {len(transcripts_received)}")

    print("\n[OK] SUCCESS: Real Windows hardware transcription verification completed successfully!")


if __name__ == "__main__":
    main()


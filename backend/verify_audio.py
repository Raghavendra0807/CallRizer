"""Manual Windows Hardware Verification Script for Callrizer Phase 1.

Runs a live 5-second dual audio capture test on actual hardware endpoints,
displaying live volume levels for both microphone and system audio loopback.
"""

import sys
import time
from app.audio.audio_manager import audio_manager
from app.audio.devices import enumerate_audio_devices


def main():
    print("=" * 65)
    print(" Callrizer Phase 1 - Windows Hardware Audio Verification")
    print("=" * 65)

    # 1. Device Enumeration
    print("\n[1/4] Enumerating physical input and output devices...")
    devices = enumerate_audio_devices()

    print(f"  Found {len(devices.microphones)} microphone(s):")
    for mic in devices.microphones:
        star = " (DEFAULT)" if mic.is_default else ""
        print(f"   * {mic.name} [ID: {mic.id[:24]}...]{star}")

    print(f"  Found {len(devices.speakers)} output speaker(s):")
    for spk in devices.speakers:
        star = " (DEFAULT)" if spk.is_default else ""
        print(f"   * {spk.name} [ID: {spk.id[:24]}...]{star}")

    if not devices.microphones:
        print("\n[!] WARNING: No microphones detected. Unit tests pass, but hardware mic is missing.")
    if not devices.speakers:
        print("\n[!] WARNING: No output devices detected.")

    # 2. Starting Dual Capture
    print("\n[2/4] Starting dual audio capture session (16 kHz mono)...")
    status = audio_manager.start()
    print(f"  Capture active: {status.active}")
    print(f"  Microphone state: {status.microphone.state.value}")
    print(f"  System audio state: {status.system_audio.state.value}")

    # 3. Live Volume Telemetry
    print("\n[3/4] Capturing audio for 5 seconds. Speak into your mic or play sound:")
    print("  Time | Mic dB | Mic RMS | Sys dB | Sys RMS")
    print("  " + "-" * 45)

    start_time = time.time()
    for _ in range(25):  # 25 updates x 0.2s = 5 seconds
        time.sleep(0.2)
        elapsed = time.time() - start_time
        mic_lvl = audio_manager._latest_mic_level
        sys_lvl = audio_manager._latest_sys_level
        print(
            f"  {elapsed:4.1f}s | {mic_lvl.db:6.1f} | {mic_lvl.rms * 100:6.1f}% | "
            f"{sys_lvl.db:6.1f} | {sys_lvl.rms * 100:6.1f}%"
        )

    # 4. Summary & Buffers
    print("\n[4/4] Stopping capture session and inspecting buffers...")
    stop_status = audio_manager.stop()

    mic_chunks = audio_manager.mic_buffer.size
    sys_chunks = audio_manager.sys_buffer.size
    mic_dur = audio_manager.mic_buffer.total_duration_seconds
    sys_dur = audio_manager.sys_buffer.total_duration_seconds

    print(f"  Captured Mic chunks: {mic_chunks} (~{mic_dur:.2f}s audio)")
    print(f"  Captured Sys chunks: {sys_chunks} (~{sys_dur:.2f}s audio)")
    print(f"  Final active state: {stop_status.active}")

    if mic_chunks > 0 and sys_chunks > 0:
        print("\n[OK] SUCCESS: Both microphone and system loopback streams captured successfully!")
    else:
        print("\n[!] Notice: One or both streams captured zero chunks.")


if __name__ == "__main__":
    main()

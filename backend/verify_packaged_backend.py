"""End-to-end verification script for standalone packaged Callrizer backend executable."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import httpx
import websockets
import asyncio

BACKEND_DIR = Path(__file__).resolve().parent
PACKAGE_DIR = BACKEND_DIR / "dist" / "callrizer-backend"
EXE_PATH = PACKAGE_DIR / "callrizer-backend.exe"

LOCAL_APP_DATA = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
TOKEN_FILE = Path(LOCAL_APP_DATA) / "Callrizer" / "session.token"

BASE_URL = "http://127.0.0.1:8000"
WS_URL = "ws://127.0.0.1:8000/ws"


def print_header(title: str):
    print("\n" + "=" * 70)
    print(f" {title}")
    print("=" * 70)


def print_step(step_num: int, name: str, passed: bool, notes: str = ""):
    status_str = "[PASS]" if passed else "[FAIL]"
    print(f"Test {step_num:<2} | {name:<42} | {status_str} | {notes}")


async def test_websocket():
    """Verify WebSocket handshake and ping-pong communication."""
    async with websockets.connect(WS_URL, close_timeout=3.0) as ws:
        # Expect connection_init or greeting
        init_raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
        init_data = json.loads(init_raw)
        
        # Send ping
        ping_msg = {"type": "ping", "timestamp": time.time()}
        await ws.send(json.dumps(ping_msg))
        
        # Expect pong
        pong_raw = await asyncio.wait_for(ws.recv(), timeout=3.0)
        pong_data = json.loads(pong_raw)
        assert pong_data.get("type") in ("pong", "ping"), f"Unexpected WS response: {pong_data}"
        return True


def run_verification():
    print_header("CALLRIZER — STANDALONE PACKAGED BACKEND VERIFICATION")

    if not EXE_PATH.exists():
        print(f"ERROR: Packaged executable not found at: {EXE_PATH}")
        sys.exit(1)

    print(f"[+] Packaged Binary Path: {EXE_PATH}")
    print(f"[+] Target Base URL:      {BASE_URL}")

    # Launch the standalone process
    print("\n[1/3] Launching standalone callrizer-backend.exe...")
    start_time = time.time()
    
    proc = subprocess.Popen(
        [str(EXE_PATH)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    client = httpx.Client(base_url=BASE_URL, timeout=10.0)
    
    # Wait for server to be responsive
    healthy = False
    attempts = 0
    while time.time() - start_time < 20.0:
        attempts += 1
        try:
            resp = client.get("/health")
            if resp.status_code == 200:
                healthy = True
                break
        except Exception:
            pass
        time.sleep(0.3)

    if not healthy:
        print("[FAIL] Server failed to respond to /health within 20 seconds.")
        proc.kill()
        out, err = proc.communicate(timeout=5)
        print("Stdout:\n", out)
        print("Stderr:\n", err)
        sys.exit(1)

    launch_duration_ms = (time.time() - start_time) * 1000.0
    print(f" [+] Server responded to /health in {launch_duration_ms:.1f} ms (after {attempts} attempts)\n")

    print("[2/3] Executing 10 Verification Scenarios...")
    print("-" * 70)

    # 1. Root & Health
    r1 = client.get("/health")
    pass1 = r1.status_code == 200 and r1.json().get("status") == "ok"
    print_step(1, "Server Health Endpoint (/health)", pass1, f"status={r1.json().get('status')}")

    # 2. System Models
    r2 = client.get("/system/models")
    pass2 = r2.status_code == 200 and len(r2.json().get("models", [])) >= 3
    model_count = len(r2.json().get("models", [])) if pass2 else 0
    print_step(2, "System Model Diagnostics (/system/models)", pass2, f"{model_count} models audited")

    # 3. Audio Devices
    r3 = client.get("/audio/devices")
    pass3 = r3.status_code == 200 and "microphones" in r3.json()
    mic_count = len(r3.json().get("microphones", [])) if pass3 else 0
    print_step(3, "WASAPI Audio Device Enumeration", pass3, f"{mic_count} mics enumerated")

    # 4. Audio Status
    r4 = client.get("/audio/status")
    pass4 = r4.status_code == 200 and "active" in r4.json()
    print_step(4, "Audio Subsystem Status (/audio/status)", pass4, f"active={r4.json().get('active')}")

    # 5. Transcription Status
    r5 = client.get("/transcription/status")
    pass5 = r5.status_code == 200 and "active" in r5.json()
    print_step(5, "Transcription Status", pass5, f"active={r5.json().get('active')}")

    # 6. Diarization Status
    r6 = client.get("/diarization/status")
    pass6 = r6.status_code == 200 and "speakers" in r6.json()
    print_step(6, "Speaker Diarization Status", pass6, f"speakers={len(r6.json().get('speakers', []))}")

    # 7. Intelligence Status
    r7 = client.get("/intelligence/status")
    pass7 = r7.status_code == 200 and "active_tasks" in r7.json()
    print_step(7, "Conversation Intelligence Status", pass7, f"tasks={r7.json().get('active_tasks')}")

    # 8. Attention Status
    r8 = client.get("/attention/status")
    pass8 = r8.status_code == 200 and "preferences" in r8.json()
    quiet_mode = r8.json().get("preferences", {}).get("quiet_mode") if pass8 else None
    print_step(8, "Attention Prioritization Status", pass8, f"quiet_mode={quiet_mode}")

    # 9. WebSocket Handshake & Ping-Pong
    try:
        pass9 = asyncio.run(test_websocket())
        ws_note = "WebSocket ping/pong verified"
    except Exception as exc:
        pass9 = False
        ws_note = f"WS Error: {exc}"
    print_step(9, "Live WebSocket Connection & Gateway", pass9, ws_note)

    # 10. Controlled Shutdown with Token
    token = None
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()

    pass10 = False
    shutdown_note = ""
    if token:
        headers = {"X-Callrizer-Shutdown-Token": token}
        r10 = client.post("/system/shutdown", headers=headers)
        if r10.status_code == 200 and r10.json().get("status") == "shutting_down":
            # Wait for process exit
            try:
                proc.wait(timeout=5.0)
                pass10 = True
                shutdown_note = f"Exit code: {proc.returncode} (clean termination)"
            except subprocess.TimeoutExpired:
                proc.kill()
                shutdown_note = "Process timed out on exit, killed forcefully"
        else:
            proc.kill()
            shutdown_note = f"HTTP {r10.status_code}: {r10.text}"
    else:
        proc.kill()
        shutdown_note = "Session token file not found"

    print_step(10, "Controlled Safe Shutdown (/system/shutdown)", pass10, shutdown_note)
    print("-" * 70)

    # Summary
    all_passed = all([pass1, pass2, pass3, pass4, pass5, pass6, pass7, pass8, pass9, pass10])
    passed_count = sum([pass1, pass2, pass3, pass4, pass5, pass6, pass7, pass8, pass9, pass10])

    print("\n[3/3] Final Verification Results:")
    print(f" [+] Scenarios Passed: {passed_count} / 10 ({passed_count * 10}%)")
    print(f" [+] Clean Process Exit: {'Yes' if pass10 else 'No'}")
    
    if all_passed:
        print("\n=================================================================")
        print(" ALL PACKAGED BACKEND END-TO-END VERIFICATION CHECKS PASSED!")
        print("=================================================================\n")
        sys.exit(0)
    else:
        print("\n=================================================================")
        print(" SOME VERIFICATION CHECKS FAILED.")
        print("=================================================================\n")
        sys.exit(1)


if __name__ == "__main__":
    run_verification()

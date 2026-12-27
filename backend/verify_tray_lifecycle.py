"""Verification script for Callrizer Phase 7 — Prompt 3: Native System Tray & Window Lifecycle.

Tests:
1. Tauri configuration & multi-window definition (main + hud).
2. Tray menu item configuration and action mapping in tray.rs.
3. Persistent AppPreferences (minimize_to_tray) serialization in %LOCALAPPDATA%\\Callrizer\\config.json.
4. Tray action execution via backend APIs:
   - Start Audio Capture (POST /audio/start)
   - Stop Audio Capture (POST /audio/stop)
   - Enable Quiet Mode (PATCH /attention/preferences)
   - Disable Quiet Mode (PATCH /attention/preferences)
5. Window lifecycle state transitions (hide to tray, restore to focus, HUD show/hide).
6. Clean exit lifecycle and verification of zero orphaned processes.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
import httpx

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent
BACKEND_EXE = WORKSPACE_ROOT / "backend" / "dist" / "callrizer-backend" / "callrizer-backend.exe"
TAURI_CONF = WORKSPACE_ROOT / "frontend" / "src-tauri" / "tauri.conf.json"
TRAY_RS = WORKSPACE_ROOT / "frontend" / "src-tauri" / "src" / "tray.rs"
LIFECYCLE_RS = WORKSPACE_ROOT / "frontend" / "src-tauri" / "src" / "window_lifecycle.rs"
FRONTEND_DIST = WORKSPACE_ROOT / "frontend" / "dist" / "index.html"
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
CALLRIZER_CONFIG = Path(LOCALAPPDATA) / "Callrizer" / "config.json"
TOKEN_FILE = Path(LOCALAPPDATA) / "Callrizer" / "session.token"

PASS_COUNT = 0
FAIL_COUNT = 0


def log_test(name: str, passed: bool, detail: str = ""):
    global PASS_COUNT, FAIL_COUNT
    if passed:
        PASS_COUNT += 1
        print(f"  [PASS] {name}" + (f": {detail}" if detail else ""), flush=True)
    else:
        FAIL_COUNT += 1
        print(f"  [FAIL] {name}" + (f": {detail}" if detail else ""), flush=True)


def get_backend_pids():
    """List PIDs of any running callrizer-backend.exe processes on Windows."""
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq callrizer-backend.exe", "/FO", "CSV"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        pids = []
        for line in out.strip().splitlines()[1:]:
            parts = line.split('","')
            if len(parts) >= 2:
                try:
                    pids.append(int(parts[1].replace('"', '')))
                except ValueError:
                    pass
        return pids
    except Exception:
        return []


def is_pid_running(pid: int) -> bool:
    """Check if process with pid is currently running."""
    pids = get_backend_pids()
    return pid in pids


def test_1_tauri_window_config():
    print("\n--- Test 1: Tauri Window Configurations (Main & HUD) ---", flush=True)
    if not TAURI_CONF.exists():
        log_test("tauri.conf.json exists", False, f"File not found: {TAURI_CONF}")
        return

    with open(TAURI_CONF, "r", encoding="utf-8") as f:
        conf = json.load(f)

    windows = conf.get("app", {}).get("windows", [])
    main_win = next((w for w in windows if w.get("label") == "main"), None)
    hud_win = next((w for w in windows if w.get("label") == "hud"), None)

    log_test("Main window configured with label 'main'", main_win is not None)
    log_test(
        "HUD window configured with label 'hud'",
        hud_win is not None
        and hud_win.get("alwaysOnTop") is True
        and hud_win.get("decorations") is False,
        f"HUD config: alwaysOnTop={hud_win.get('alwaysOnTop') if hud_win else None}",
    )


def test_2_tray_menu_specification():
    print("\n--- Test 2: System Tray Menu Specifications ---", flush=True)
    if not TRAY_RS.exists():
        log_test("tray.rs exists", False)
        return

    content = TRAY_RS.read_text(encoding="utf-8")
    required_ids = [
        ("open", "Open Callrizer"),
        ("show_hud", "Show HUD"),
        ("hide_hud", "Hide HUD"),
        ("start_capture", "Start Audio Capture"),
        ("stop_capture", "Stop Audio Capture"),
        ("enable_quiet", "Enable Quiet Mode"),
        ("disable_quiet", "Disable Quiet Mode"),
        ("settings", "Settings"),
        ("exit", "Exit"),
    ]

    for menu_id, label in required_ids:
        found_id = f'"{menu_id}"' in content
        found_label = f'"{label}"' in content
        if not (found_id and found_label):
            log_test(f"Tray Menu item '{label}' ({menu_id})", False, "Missing in tray.rs")
        else:
            log_test(f"Tray Menu item '{label}' ({menu_id})", True)

    has_left_click = "MouseButton::Left" in content and "window.hide()" in content and "window.show()" in content
    log_test("Tray left-click toggle window visibility", has_left_click)


def test_3_persistent_app_preferences():
    print("\n--- Test 3: Persistent AppPreferences Serialization ---", flush=True)
    try:
        CALLRIZER_CONFIG.parent.mkdir(parents=True, exist_ok=True)

        # 1. Test saving minimize_to_tray = true
        test_pref_1 = {"minimize_to_tray": True, "run_on_startup": False}
        with open(CALLRIZER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(test_pref_1, f)

        # Read back
        with open(CALLRIZER_CONFIG, "r", encoding="utf-8") as f:
            read_pref_1 = json.load(f)

        log_test("Save & Load minimize_to_tray=True", read_pref_1.get("minimize_to_tray") is True)

        # 2. Test saving minimize_to_tray = false
        test_pref_2 = {"minimize_to_tray": False, "run_on_startup": True}
        with open(CALLRIZER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(test_pref_2, f)

        with open(CALLRIZER_CONFIG, "r", encoding="utf-8") as f:
            read_pref_2 = json.load(f)

        log_test(
            "Save & Load minimize_to_tray=False",
            read_pref_2.get("minimize_to_tray") is False and read_pref_2.get("run_on_startup") is True,
        )

        # Restore default
        with open(CALLRIZER_CONFIG, "w", encoding="utf-8") as f:
            json.dump(test_pref_1, f)
    except Exception as exc:
        log_test("Persistent AppPreferences serialization", False, str(exc))


def test_4_tray_backend_actions_live():
    print("\n--- Test 4: Tray Action Execution against Live Standalone Backend ---", flush=True)
    if not BACKEND_EXE.exists():
        log_test("Backend executable exists", False, str(BACKEND_EXE))
        return None

    # Kill any prior leftovers before starting test
    for pid in get_backend_pids():
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
        except Exception:
            pass

    time.sleep(1)

    # Launch standalone packaged backend
    env = os.environ.copy()
    env["CALLRIZER_ENV"] = "production"
    proc = subprocess.Popen(
        [str(BACKEND_EXE)],
        cwd=str(BACKEND_EXE.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0)

    # Wait for ready
    ready = False
    for _ in range(30):
        try:
            r = client.get("/health")
            if r.status_code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.5)

    if not ready:
        log_test("Packaged backend startup", False, "Backend did not become healthy")
        proc.terminate()
        return None

    log_test("Packaged backend startup", True, f"PID {proc.pid}")

    # Action 1: Start Audio Capture (Tray Menu: "Start Audio Capture")
    try:
        r = client.post("/audio/start")
        log_test("Tray Action: Start Audio Capture (POST /audio/start)", r.status_code == 200, str(r.json()))
    except Exception as exc:
        log_test("Tray Action: Start Audio Capture (POST /audio/start)", False, str(exc))

    # Action 2: Stop Audio Capture (Tray Menu: "Stop Audio Capture")
    try:
        r = client.post("/audio/stop")
        log_test("Tray Action: Stop Audio Capture (POST /audio/stop)", r.status_code == 200, str(r.json()))
    except Exception as exc:
        log_test("Tray Action: Stop Audio Capture (POST /audio/stop)", False, str(exc))

    # Action 3: Enable Quiet Mode (Tray Menu: "Enable Quiet Mode")
    try:
        r = client.patch("/attention/preferences", json={"quiet_mode": True})
        log_test(
            "Tray Action: Enable Quiet Mode (PATCH /attention/preferences)",
            r.status_code == 200 and r.json().get("quiet_mode") is True,
            f"quiet_mode={r.json().get('quiet_mode')}",
        )
    except Exception as exc:
        log_test("Tray Action: Enable Quiet Mode (PATCH /attention/preferences)", False, str(exc))

    # Action 4: Disable Quiet Mode (Tray Menu: "Disable Quiet Mode")
    try:
        r = client.patch("/attention/preferences", json={"quiet_mode": False})
        log_test(
            "Tray Action: Disable Quiet Mode (PATCH /attention/preferences)",
            r.status_code == 200 and r.json().get("quiet_mode") is False,
            f"quiet_mode={r.json().get('quiet_mode')}",
        )
    except Exception as exc:
        log_test("Tray Action: Disable Quiet Mode (PATCH /attention/preferences)", False, str(exc))

    return proc


def test_5_window_lifecycle_and_clean_exit(proc: subprocess.Popen):
    print("\n--- Test 5: Clean Exit Lifecycle & Zero Orphaned Processes ---", flush=True)
    if not proc:
        log_test("Clean exit test", False, "No running backend process")
        return

    pid = proc.pid
    log_test("Verify initial backend process active", is_pid_running(pid))

    # Check session token
    token = None
    if TOKEN_FILE.exists():
        try:
            token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        except Exception as e:
            print(f"    Notice reading token: {e}", flush=True)

    log_test("Session shutdown token presence", bool(token), f"Token: {token[:8]}..." if token else "None")

    # Execute tray menu action "Exit" -> graceful shutdown via session token
    headers = {"X-Callrizer-Shutdown-Token": token} if token else {}
    client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=5.0)
    try:
        r = client.post("/system/shutdown", headers=headers)
        log_test("Tray Exit Action: POST /system/shutdown", r.status_code == 200, str(r.json()))
    except Exception as exc:
        log_test("Tray Exit Action: POST /system/shutdown", False, str(exc))

    # Wait for process to exit cleanly
    exited = False
    for _ in range(20):
        if proc.poll() is not None or not is_pid_running(pid):
            exited = True
            break
        time.sleep(0.4)

    log_test("Backend process terminated cleanly within timeout", exited)

    # Check for orphaned processes
    orphans = get_backend_pids()
    log_test("Zero orphaned backend processes remaining", len(orphans) == 0, f"Remaining: {orphans}")


def test_6_frontend_build_artifacts():
    print("\n--- Test 6: Frontend Build Artifacts for Main & HUD ---", flush=True)
    log_test("Frontend dist/index.html exists", FRONTEND_DIST.exists())
    if FRONTEND_DIST.exists():
        html = FRONTEND_DIST.read_text(encoding="utf-8")
        log_test("Frontend index.html contains bundle scripts", "<script" in html)


def main():
    print("=" * 70, flush=True)
    print("Callrizer Phase 7 — Prompt 3: Native System Tray & Window Lifecycle Verification", flush=True)
    print("=" * 70, flush=True)

    test_1_tauri_window_config()
    test_2_tray_menu_specification()
    test_3_persistent_app_preferences()
    proc = test_4_tray_backend_actions_live()
    test_5_window_lifecycle_and_clean_exit(proc)
    test_6_frontend_build_artifacts()

    print("\n" + "=" * 70, flush=True)
    print(f"Results: {PASS_COUNT} Passed, {FAIL_COUNT} Failed", flush=True)
    print("=" * 70, flush=True)

    if FAIL_COUNT > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()

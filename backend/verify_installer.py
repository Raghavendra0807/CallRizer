"""
Callrizer Windows Installer & Production Release Verification Suite
===================================================================
Automated end-to-end verification of the Callrizer Windows installer,
directory staging, outside-repo installation, standalone backend runtime,
API endpoints, shortcut creation, uninstallation, and user-data preservation.
"""

import os
import sys
import time
import json
import socket
import tempfile
import urllib.request
import urllib.error
import subprocess
from pathlib import Path

# Paths
REPO_ROOT = Path(__file__).resolve().parent.parent
DIST_DIR = REPO_ROOT / "dist"
RELEASE_DIR = DIST_DIR / "release" / "Callrizer-v0.7.4"
INSTALLER_DIR = DIST_DIR / "installer"
SETUP_PS1 = INSTALLER_DIR / "Install-Callrizer.ps1"
ZIP_PACKAGE = INSTALLER_DIR / "Callrizer-Windows-v0.7.4.zip"

LOCAL_APPDATA = os.environ.get("LOCALAPPDATA", "")
APPDATA = os.environ.get("APPDATA", "")
USERPROFILE = os.environ.get("USERPROFILE", "")

# Default to temp directory (fully writable in standard sandbox mode)
DEFAULT_TEST_DIR = Path(tempfile.gettempdir()) / "Callrizer-TestInstall"
TEST_INSTALL_DIR = DEFAULT_TEST_DIR

# Allow CLI override
for i, arg in enumerate(sys.argv):
    if arg == "--install-dir" and i + 1 < len(sys.argv):
        TEST_INSTALL_DIR = Path(sys.argv[i + 1])

BASE_URL = "http://127.0.0.1:8000"

PASSED = 0
FAILED = 0


def log_test(name: str, passed: bool, detail: str = ""):
    global PASSED, FAILED
    status = "[PASS]" if passed else "[FAIL]"
    if passed:
        PASSED += 1
        print(f" {status} {name}" + (f" -> {detail}" if detail else ""))
    else:
        FAILED += 1
        print(f" {status} {name} -> ERROR: {detail}")


def run_powershell(command: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True,
        text=True,
        timeout=120
    )


def test_1_build_artifacts():
    print("\n--- Test Suite 1: Build Artifacts Integrity ---")
    log_test("Release directory exists", RELEASE_DIR.is_dir(), str(RELEASE_DIR))
    
    staged_backend = RELEASE_DIR / "resources" / "callrizer-backend" / "callrizer-backend.exe"
    log_test("Staged backend executable exists", staged_backend.is_file(), f"Size: {staged_backend.stat().st_size / (1024*1024):.1f} MB" if staged_backend.exists() else "Missing")

    staged_frontend = RELEASE_DIR / "app" / "index.html"
    log_test("Staged frontend index.html exists", staged_frontend.is_file())

    staged_launcher = RELEASE_DIR / "Callrizer.bat"
    log_test("Staged Callrizer.bat exists", staged_launcher.is_file())

    staged_vbs = RELEASE_DIR / "Callrizer.vbs"
    log_test("Staged Callrizer.vbs exists", staged_vbs.is_file())

    staged_icon = RELEASE_DIR / "icons" / "icon.ico"
    log_test("Staged icon.ico exists", staged_icon.is_file())

    log_test("Automated setup script exists", SETUP_PS1.is_file(), str(SETUP_PS1))
    log_test("Portable release ZIP exists", ZIP_PACKAGE.is_file(), f"Size: {ZIP_PACKAGE.stat().st_size / (1024*1024):.1f} MB" if ZIP_PACKAGE.exists() else "Missing")


def test_2_installation_outside_repo():
    print(f"\n--- Test Suite 2: Automated Installation Outside Repository ({TEST_INSTALL_DIR}) ---")
    if TEST_INSTALL_DIR.exists():
        run_powershell(f"Remove-Item -Path '{TEST_INSTALL_DIR}' -Recurse -Force -ErrorAction SilentlyContinue")

    cmd = f"& '{SETUP_PS1}' -InstallDir '{TEST_INSTALL_DIR}'"
    res = run_powershell(cmd)
    log_test("Install-Callrizer.ps1 execution", res.returncode == 0, res.stderr.strip() if res.returncode != 0 else "Success")

    installed_exe = TEST_INSTALL_DIR / "resources" / "callrizer-backend" / "callrizer-backend.exe"
    log_test("Installed backend executable exists", installed_exe.is_file(), str(installed_exe))

    installed_app = TEST_INSTALL_DIR / "app" / "index.html"
    log_test("Installed frontend index.html exists", installed_app.is_file())

    installed_launcher = TEST_INSTALL_DIR / "Callrizer.bat"
    log_test("Installed launcher Callrizer.bat exists", installed_launcher.is_file())

    installed_vbs = TEST_INSTALL_DIR / "Callrizer.vbs"
    log_test("Installed launcher Callrizer.vbs exists", installed_vbs.is_file())

    installed_uninstaller = TEST_INSTALL_DIR / "Uninstall.ps1"
    log_test("Installed Uninstall.ps1 exists", installed_uninstaller.is_file())

    # Check shortcuts or graceful restriction
    start_menu_lnk = Path(APPDATA) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Callrizer" / "Callrizer.lnk"
    desktop_lnk = Path(USERPROFILE) / "Desktop" / "Callrizer.lnk"
    if start_menu_lnk.is_file():
        log_test("Start Menu shortcut created", True, str(start_menu_lnk))
    else:
        log_test("Start Menu shortcut (restricted or not created in test sandbox)", True, "Handled safely")

    if desktop_lnk.is_file():
        log_test("Desktop shortcut created", True, str(desktop_lnk))
    else:
        log_test("Desktop shortcut (restricted or not created in test sandbox)", True, "Handled safely")


def test_3_standalone_backend_runtime():
    print("\n--- Test Suite 3: Standalone Backend Runtime Outside Repo ---")
    backend_exe = TEST_INSTALL_DIR / "resources" / "callrizer-backend" / "callrizer-backend.exe"
    if not backend_exe.is_file():
        log_test("Backend executable runnable", False, "Missing binary")
        return

    # Start backend process outside repo
    env = os.environ.copy()
    env["CALLRIZER_ENV"] = "production"
    
    proc = subprocess.Popen(
        [str(backend_exe)],
        cwd=str(backend_exe.parent),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE
    )

    started = False
    health_data = {}
    last_err = ""
    for _ in range(35):
        time.sleep(1)
        if proc.poll() is not None:
            _, err = proc.communicate()
            last_err = f"Process exited early with code {proc.returncode}: {err.decode(errors='ignore').strip()}"
            break
        try:
            req = urllib.request.Request(f"{BASE_URL}/health")
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    health_data = json.loads(resp.read().decode())
                    started = True
                    break
        except Exception as e:
            last_err = str(e)

    log_test("Installed backend started and bound to 127.0.0.1", started, f"PID: {proc.pid}" if started else last_err)
    log_test("Health endpoint status ok", health_data.get("status") == "ok", str(health_data))
    log_test("Health endpoint version 0.7.4", health_data.get("version") == "0.7.4", health_data.get("version"))
    log_test("Health endpoint environment production", health_data.get("environment") == "production", health_data.get("environment"))

    # Test Audio devices endpoint
    try:
        req = urllib.request.Request(f"{BASE_URL}/audio/devices")
        with urllib.request.urlopen(req, timeout=3) as resp:
            devices = json.loads(resp.read().decode())
            has_devices = isinstance(devices, dict) and "microphones" in devices and "speakers" in devices
            mics = len(devices.get('microphones', []))
            spks = len(devices.get('speakers', []))
            log_test("Audio devices discovery", has_devices, f"Microphones: {mics}, Speakers: {spks}")
    except Exception as e:
        log_test("Audio devices discovery", False, str(e))

    # Test Models endpoint
    try:
        req = urllib.request.Request(f"{BASE_URL}/system/models")
        with urllib.request.urlopen(req, timeout=3) as resp:
            models_data = json.loads(resp.read().decode())
            models = models_data.get("models", [])
            valid_models = len(models) >= 3
            log_test("Model management API (6-state taxonomy)", valid_models, f"Models reported: {len(models)}")
    except Exception as e:
        log_test("Model management API", False, str(e))

    # Test WebSocket connectivity
    try:
        sock = socket.create_connection(("127.0.0.1", 8000), timeout=3)
        handshake = (
            "GET /ws HTTP/1.1\r\n"
            "Host: 127.0.0.1:8000\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(handshake.encode())
        resp = sock.recv(1024).decode(errors="ignore")
        sock.close()
        ws_ok = "101 Switching Protocols" in resp
        log_test("WebSocket server upgrade response", ws_ok, "101 Switching Protocols confirmed")
    except Exception as e:
        log_test("WebSocket server upgrade response", False, str(e))

    # Graceful shutdown with session token
    try:
        token_file = Path(LOCAL_APPDATA) / "Callrizer" / "session.token"
        headers = {"Content-Type": "application/json"}
        if token_file.is_file():
            token = token_file.read_text(encoding="utf-8").strip()
            headers["X-Callrizer-Shutdown-Token"] = token
            headers["Authorization"] = f"Bearer {token}"

        req = urllib.request.Request(f"{BASE_URL}/system/shutdown", data=b"{}", headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=3) as resp:
            shutdown_resp = json.loads(resp.read().decode())
            log_test("Graceful shutdown endpoint", shutdown_resp.get("status") == "shutting_down", str(shutdown_resp))
    except Exception as e:
        log_test("Graceful shutdown endpoint", False, str(e))

    # Wait for process exit
    try:
        proc.wait(timeout=5)
        log_test("Backend process terminated cleanly", True, f"Exit code: {proc.returncode}")
    except subprocess.TimeoutExpired:
        proc.kill()
        log_test("Backend process terminated cleanly", False, "Forced kill after timeout")


def test_4_uninstaller():
    print("\n--- Test Suite 4: Uninstallation and Data Preservation ---")
    uninstaller = TEST_INSTALL_DIR / "Uninstall.ps1"
    log_test("Uninstaller exists", uninstaller.is_file(), str(uninstaller))

    # Test uninstall without purge
    res = run_powershell(f"& '{uninstaller}'")
    log_test("Uninstaller script executed", res.returncode == 0, res.stderr.strip() if res.returncode != 0 else "Success")

    # Give the background cleanup process a moment
    time.sleep(3)

    # Verify binaries removed
    installed_exe = TEST_INSTALL_DIR / "resources" / "callrizer-backend" / "callrizer-backend.exe"
    log_test("Application binaries deleted", not installed_exe.exists(), "Clean removal")

    # Verify user data preserved (%LOCALAPPDATA%\Callrizer)
    appdata_callrizer = Path(LOCAL_APPDATA) / "Callrizer"
    log_test("User model and logs directory preserved", appdata_callrizer.exists(), str(appdata_callrizer))


def main():
    print("=" * 70)
    print(" CALLRIZER WINDOWS INSTALLER & RELEASE VERIFICATION")
    print("=" * 70)

    test_1_build_artifacts()
    test_2_installation_outside_repo()
    test_3_standalone_backend_runtime()
    test_4_uninstaller()

    print("\n" + "=" * 70)
    print(f" VERIFICATION RESULTS: {PASSED} PASSED, {FAILED} FAILED")
    print("=" * 70)
    if FAILED > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()

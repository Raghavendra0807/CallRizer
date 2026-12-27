# Callrizer — Windows Backend Packaging & Production Preparation

## 1. Executive Summary

Phase 7 Prompt 1 transitions the Callrizer FastAPI backend from a development virtual-environment CLI process into a self-contained, standalone Windows desktop backend package (`callrizer-backend.exe`).

The packaged backend executes natively on Windows 10/11 x86_64 without requiring Python or development toolchains to be installed on the host machine.

---

## 2. Packaging Architecture

### 2.1 One-Folder Mode (`--onedir`) Strategy
Callrizer includes substantial C++ native dependencies with SIMD and AVX hardware acceleration:
- **CTranslate2**: C++ inference engine for `faster-whisper` (`ctranslate2.pyd`, `ctranslate2.dll`, OpenMP DLLs).
- **ONNX Runtime**: CPU Execution Provider (`onnxruntime.dll`, `onnxruntime_providers_shared.dll`).
- **SoundCard & cffi**: Windows WASAPI loopback and COM endpoint bindings.

**Why one-folder mode (`--onedir`) was selected over one-file (`--onefile`)**:
1. **Startup Latency**: One-folder mode launches in **1.58 seconds** compared to 10–25 seconds in `--onefile` (which repeatedly extracts hundreds of megabytes into `%TEMP%` on every launch).
2. **DLL Loading Reliability**: Avoids `%TEMP%` file-lock conflicts, antivirus false positives, and shared memory corruption.
3. **Asset Stability**: Pre-extracted data files (such as `faster_whisper/assets/silero_vad_v6.onnx`) reside in known, stable directory hierarchies.

### 2.2 PyInstaller Specification (`backend/callrizer_backend.spec`)
The spec file orchestrates:
- **Binary Collection**: Automatically gathers `ctranslate2` and `onnxruntime` dynamic shared libraries.
- **Data Collection**: Automatically bundles `faster_whisper` assets (`silero_vad_v6.onnx`).
- **Hidden Imports**: Covers `uvicorn` protocols (`http`, `websockets`, `lifespan`), `pydantic_settings`, `scipy.signal`, `cffi`, and `app.*` submodules.
- **Exclusions**: Strips out development test suites (`pytest`, `pytest_asyncio`), GUI toolkits (`tkinter`, `matplotlib`, `PIL`), and sensitive development `.env` files.

---

## 3. Production Configuration & Windows Directories

The backend enforces strict separation between development and production modes:

| Resource | Windows Production Path | Purpose |
| :--- | :--- | :--- |
| **Root AppData** | `%LOCALAPPDATA%\Callrizer\` | Base directory for runtime state |
| **Configuration** | `%LOCALAPPDATA%\Callrizer\` | User preferences and app settings |
| **Model Storage** | `%LOCALAPPDATA%\Callrizer\models\` | Silero VAD, faster-whisper, and CAM++ weights |
| **Rotating Logs** | `%LOCALAPPDATA%\Callrizer\logs\callrizer.log` | Diagnostic telemetry (5 MB max, 3 backups) |
| **Session Token** | `%LOCALAPPDATA%\Callrizer\session.token` | Ephemeral launch token for shutdown authorization |

*Security & Isolation*:
- Preserves strict binding to loopback only: `127.0.0.1:8000`.
- Automatically redacts session tokens and prevents logging raw audio Float32 buffers or unredacted transcript texts.

---

## 4. System Lifecycle & Model Endpoints

### 4.1 Controlled Shutdown (`POST /system/shutdown`)
Provides graceful programmatic termination:
1. Validates caller via `X-Callrizer-Shutdown-Token` or `Authorization: Bearer <token>` against the ephemeral per-session token.
2. Stops `AudioManager` (terminating WASAPI loopback and microphone capture threads).
3. Stops `TranscriptionManager` (stopping background speech segmenters and worker threads).
4. Closes active WebSocket connections with code 1001 ("Server shutting down").
5. Deletes `%LOCALAPPDATA%\Callrizer\session.token`.
6. Sends HTTP 200 response to client before terminating the process with exit code 0.
7. Safe and idempotent against repeated requests.

### 4.2 Model Diagnostics (`GET /system/models`)
Returns a structured inventory of required model assets:
- **Silero VAD v6** (~2 MB): Verified in packaged assets.
- **faster-whisper base** (~145 MB): Audited on disk and in memory.
- **CAM++ VoxCeleb** (~28 MB): Audited on disk and in memory.
- Overall readiness flag (`all_ready: bool`).
- Available and total disk space on the models drive via `shutil.disk_usage`.
- No large models are downloaded silently during server startup.

---

## 5. Verification & Benchmark Telemetry

### 5.1 Standalone Packaged Executable Verification
Ran `backend/verify_packaged_backend.py` directly against `dist\callrizer-backend\callrizer-backend.exe`:

```
======================================================================
 CALLRIZER — STANDALONE PACKAGED BACKEND VERIFICATION
======================================================================
[+] Packaged Binary Path: C:\...\backend\dist\callrizer-backend\callrizer-backend.exe
[+] Target Base URL:      http://127.0.0.1:8000

[1/3] Launching standalone callrizer-backend.exe...
 [+] Server responded to /health in 1584.0 ms (after 1 attempts)

[2/3] Executing 10 Verification Scenarios...
----------------------------------------------------------------------
Test 1  | Server Health Endpoint (/health)           | [PASS] | status=ok
Test 2  | System Model Diagnostics (/system/models)  | [PASS] | 3 models audited
Test 3  | WASAPI Audio Device Enumeration            | [PASS] | 2 mics enumerated
Test 4  | Audio Subsystem Status (/audio/status)     | [PASS] | active=False
Test 5  | Transcription Status                       | [PASS] | active=False
Test 6  | Speaker Diarization Status                 | [PASS] | speakers=1
Test 7  | Conversation Intelligence Status           | [PASS] | tasks=0
Test 8  | Attention Prioritization Status            | [PASS] | quiet_mode=False
Test 9  | Live WebSocket Connection & Gateway        | [PASS] | WebSocket ping/pong verified
Test 10 | Controlled Safe Shutdown (/system/shutdown) | [PASS] | Exit code: 0 (clean termination)
----------------------------------------------------------------------

[3/3] Final Verification Results:
 [+] Scenarios Passed: 10 / 10 (100%)
 [+] Clean Process Exit: Yes
```

### 5.2 Test Suites & Regressions Summary
- **Backend Unit Tests**: 91 / 91 passed (`pytest backend/tests/ -v` in 3.36s).
- **Notification Lifecycle Benchmark**: 10 / 10 passed (`verify_notifications.py` in 4.81 ms).
- **Attention Prioritization Benchmark**: 14 / 14 passed (`verify_attention.py` in 3.01 ms / event).
- **Conversation Intelligence Benchmark**: 11 / 11 passed (`verify_intelligence.py` in 3.78 ms / segment).
- **Frontend Production Build**: Succeeded (`npm --prefix frontend run build` in 220 ms).

---

## 6. Known Limitations & Next Steps

1. **Rust / Cargo Toolchain**:
   - The current host machine has Node.js and Python installed, but neither `cargo` nor MSVC Build Tools.
   - The Tauri 2 desktop shell compilation (`cargo build` / `tauri build`) will require Rust on the build machine or in CI.
2. **Next Phase (Phase 7 Prompt 2)**:
   - Implement Tauri 2 backend process supervisor (launching `callrizer-backend.exe`, polling `/health`, logging).
   - Implement Tauri 2 Windows System Tray with menu items (Open, Show/Hide HUD, Start/Stop Capture, Quiet Mode, Exit).
   - Intercept window close to minimize to tray.


# Callrizer — Tauri Backend Process Supervisor

## 1. Overview and Architecture

In Phase 7 Prompt 2, the Tauri 2 desktop shell takes complete ownership of the Python backend process lifecycle. Rather than requiring users or developers to open a terminal and run Python scripts, the Tauri application automatically locates, launches, health-checks, monitors, and gracefully shuts down the packaged backend (`callrizer-backend.exe`).

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Tauri as Tauri 2 (Rust Core)
    participant Child as Packaged Backend (callrizer-backend.exe)
    participant HTTP as 127.0.0.1:8000/health
    participant React as React 19 Frontend

    User->>Tauri: Launch Desktop Application
    Tauri->>Tauri: Check if loopback 127.0.0.1:8000 is already active
    alt Existing Server Active (Dev Mode)
        Tauri->>React: Emit Status: Ready (managed: false)
    else No Server Active (Production Mode)
        Tauri->>Child: Spawn callrizer-backend.exe (CREATE_NO_WINDOW)
        Tauri->>React: Emit Status: Starting
        loop Health Check Polling (Every 250ms, max 15s)
            Tauri->>HTTP: GET /health
            HTTP-->>Tauri: 200 OK (status: ok)
        end
        Tauri->>React: Emit Status: Ready (managed: true, PID: xxxxx)
    end
    React->>Child: Connect WebSocket (ws://127.0.0.1:8000/ws) & REST APIs
    
    Note over User,Child: App Execution & Real-Time Intelligence
    
    User->>Tauri: Close / Exit App
    Tauri->>React: Emit Status: Stopping
    Tauri->>Child: POST /system/shutdown with X-Callrizer-Shutdown-Token
    Tauri->>Child: Wait for clean termination (max 5s)
    alt Process terminates
        Child-->>Tauri: Exit Code 0
    else Process hangs
        Tauri->>Child: Force kill fallback (child.kill())
    end
    Tauri->>React: Emit Status: Stopped
```

---

## 2. Supervisor Modular Components

The Rust supervisor is implemented cleanly across dedicated modules in `frontend/src-tauri/src/`:

### 2.1 `backend_manager.rs`
- **Process State Machine**: Represents states: `Starting`, `Ready`, `Stopping`, `Stopped`, `Failed`.
- **Executable Resolution**:
  1. Checks `CALLRIZER_BACKEND_BIN` environment override.
  2. Checks Tauri 2 bundled resource directory (`resource_dir/resources/callrizer-backend/callrizer-backend.exe`).
  3. Checks relative path to running Tauri executable.
  4. Checks workspace fallback directory (`backend/dist/callrizer-backend/callrizer-backend.exe`).
- **Log Streaming**: Pipes stdout and stderr to `%LOCALAPPDATA%\Callrizer\logs\backend_process.log` in background threads.
- **Premature Crash Detection**: Checks `child.try_wait()` during startup and monitoring to flag unexpected crashes immediately with exit codes.
- **Windows Flags**: Uses `CREATE_NO_WINDOW` (flag `0x08000000`) on Windows to ensure no console window flashes on the desktop.

### 2.2 `http_client.rs`
- Minimal, zero-dependency HTTP client built using standard library `std::net::TcpStream`.
- Executes synchronous GET `/health` and POST `/system/shutdown` strictly against loopback `127.0.0.1:8000`.
- Protects against external network calls and avoids version conflicts with external HTTP crates.

### 2.3 `commands.rs`
Exposes Tauri IPC commands:
- `get_backend_status() -> BackendStatusInfo`: Returns current supervisor state, PID, managed flag, error, and uptime.
- `restart_backend() -> BackendStatusInfo`: Gracefully terminates any active process and launches a fresh supervised instance.
- `stop_backend() -> BackendStatusInfo`: Shuts down the backend gracefully.

### 2.4 `lib.rs`
- Wires the `SharedBackendManager` (`Arc<Mutex<BackendProcessManager>>`) into Tauri state.
- Automatically launches the backend in `.setup()`.
- Intercepts `RunEvent::ExitRequested` to execute the graceful shutdown sequence on application exit.

---

## 3. Secure Shutdown Sequence & Safety Guardrails

1. **Token Security**:
   - The shutdown token is generated randomly on backend startup (`secrets.token_hex(32)`).
   - Stored in `%LOCALAPPDATA%\Callrizer\session.token` with user-only permissions.
   - Read directly by Rust in `read_session_token()`.
   - **Never exposed to frontend JavaScript or logged to disk**.
2. **Graceful HTTP Shutdown**:
   - Rust sends `POST http://127.0.0.1:8000/system/shutdown` with header `X-Callrizer-Shutdown-Token`.
   - FastAPI cleans up audio capture, stops transcription, closes WebSockets, and unlinks the token file.
3. **Bounded Wait & Forced Fallback**:
   - Rust waits up to 5 seconds (`child.try_wait()`) for the child process to exit cleanly.
   - If the process fails to exit within 5 seconds, `child.kill()` is invoked.
   - **Zero orphaned processes**: The Windows process table is guaranteed clean.
4. **Development Mode Coexistence**:
   - When an existing backend is detected (`managed: false`), the shutdown sequence detaches without terminating the developer's external server.

---

## 4. Frontend Integration

### 4.1 React Hook (`frontend/src/hooks/useBackendSupervisor.ts`)
- Uses Tauri 2 `@tauri-apps/api/core` (`isTauri`, `invoke`) and `@tauri-apps/api/event` (`listen`).
- Subscribes to `backend-status-changed` events for real-time state synchronization.
- Provides seamless fallback to HTTP health polling when running in a standalone browser during development.

### 4.2 UI Components
- **`ConnectionBadge.tsx`**: Displays unified state:
  - Yellow pulsing dot: `Backend Starting...`
  - Red pulsing dot: `Backend Failed`
  - Green pulsing dot: `Connected (12ms)`
- **`HealthCard.tsx`**: Displays supervisor management state (`Managed (PID 33380)` vs `Dev / External`), uptime, and includes a **Restart** button for operational recovery.

---

## 5. Verification Results

Running [`backend/verify_supervisor_lifecycle.py`](file:///c:/Users/KRISHNA%20RAO/Desktop/my_projects/CallRizerFull/backend/verify_supervisor_lifecycle.py):

```
======================================================================
 CALLRIZER — TAURI BACKEND PROCESS SUPERVISOR VERIFICATION
======================================================================
Test 1  | Automatic Process Startup                      | [PASS] | PID=33380
Test 2  | Bounded Health-Check Readiness                 | [PASS] | 2320.0ms (1 polls)
Test 3  | Frontend Gateway WebSocket Connection          | [PASS] | Handshake and ping/pong verified
Test 4  | Bounded Health-Check Timeout Handling          | [PASS] | Timeout triggered after 1.0s
Test 5  | Unexpected Process Crash Detection             | [PASS] | Exit detected: code=1
Test 6  | Duplicate Process Startup Prevention           | [PASS] | Attached to active loopback server
Test 8  | Forced Termination Fallback                    | [PASS] | Process killed cleanly on timeout
Test 10 | Development Mode Coexistence                   | [PASS] | External backend instances preserved
Test 7  | Graceful Controlled Process Shutdown           | [PASS] | Exit code: 0
Test 9  | Zero Orphaned Processes Verification           | [PASS] | 0 orphans active
----------------------------------------------------------------------

Supervisor Test Results:
 [+] All 10 Supervisor Lifecycle Scenarios: PASSED
======================================================================
```

### Full Regression Telemetry:
- **Pytest Suite**: 91 / 91 passed (`pytest backend/tests/ -v` in 3.59s).
- **Notification Lifecycle Benchmark**: 10 / 10 passed (`verify_notifications.py` in 5.38 ms).
- **Attention Prioritization Benchmark**: 14 / 14 passed (`verify_attention.py` in 3.09 ms).
- **Conversation Intelligence Benchmark**: 11 / 11 passed (`verify_intelligence.py` in 4.00 ms).
- **Frontend Production Build**: Succeeded (`npm --prefix frontend run build` in 217 ms).


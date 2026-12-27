# Callrizer Phase 7 — Prompt 3: Native System Tray & Window Lifecycle Verification

## 1. Overview & Architecture

In Phase 7 Prompt 3, native Windows system tray integration and lifecycle management were implemented for Callrizer using Tauri 2. The desktop shell coordinates background audio capture, HUD visibility, native notifications, and clean exit orchestration.

```
                  ┌──────────────────────────────────────────────┐
                  │          Windows Notification Area           │
                  │                 (System Tray)                │
                  └───────────────┬──────────────┬───────────────┘
                                  │ Left Click   │ Right Click Menu
                                  ▼              ▼
                    Toggle Main Window           [Open Callrizer]
                    Show / Hide State            [Show HUD]
                                                 [Hide HUD]
                                                 [Start Audio Capture]
                                                 [Stop Audio Capture]
                                                 [Enable Quiet Mode]
                                                 [Disable Quiet Mode]
                                                 [Settings]
                                                 [--- Separator ---]
                                                 [Exit]
                                                 │
                                                 ├──> POST /audio/start
                                                 ├──> POST /audio/stop
                                                 ├──> PATCH /attention/preferences
                                                 └──> trigger_app_exit()
                                                          │
                                                          ▼
                                                 POST /system/shutdown
                                                 Stop WASAPI Capture
                                                 Close WebSockets
                                                 Exit Child Backend
                                                 Terminate Tauri Shell
```

---

## 2. System Tray Implementation

### Menu Specification

The system tray context menu implements the full required menu structure via `tauri::menu::MenuBuilder` in [`frontend/src-tauri/src/tray.rs`](file:///c:/Users/KRISHNA%20RAO/Desktop/my_projects/CallRizerFull/frontend/src-tauri/src/tray.rs):

| Menu ID | Menu Label | Action / Target Endpoint | Description |
|---|---|---|---|
| `open` | **Open Callrizer** | `main_window.show()`, `unminimize()`, `set_focus()` | Restores and focuses the main application window |
| `show_hud` | **Show HUD** | `hud_window.show()`, emit `"show-hud"` | Displays and focuses the floating always-on-top HUD |
| `hide_hud` | **Hide HUD** | `hud_window.hide()`, emit `"hide-hud"` | Hides the floating HUD |
| `start_capture` | **Start Audio Capture** | `POST http://127.0.0.1:8000/audio/start` | Activates dual WASAPI loopback & microphone capture |
| `stop_capture` | **Stop Audio Capture** | `POST http://127.0.0.1:8000/audio/stop` | Halts audio capture streams cleanly |
| `enable_quiet` | **Enable Quiet Mode** | `PATCH http://127.0.0.1:8000/attention/preferences` (`{"quiet_mode": true}`) | Mutes non-critical alerts |
| `disable_quiet` | **Disable Quiet Mode** | `PATCH http://127.0.0.1:8000/attention/preferences` (`{"quiet_mode": false}`) | Restores normal alert sounds and popups |
| `settings` | **Settings** | Focus main window & emit `"open-settings"` | Navigates to desktop settings panel |
| `separator` | *Separator* | Predefined menu separator | Visual separation before exit action |
| `exit` | **Exit** | `trigger_app_exit()` | Clean full application exit |

### Tray Left-Click Behavior
Left-clicking the tray icon inspects the current visibility state of the `"main"` window:
- If visible: hides the window to the tray (`window.hide()`).
- If hidden or minimized: unminimizes, shows, and focuses the window (`window.show()`, `window.unminimize()`, `window.set_focus()`).

---

## 3. Window Lifecycle & `minimize_to_tray`

### Preference Persistence
Application preferences are persisted as JSON in `%LOCALAPPDATA%\Callrizer\config.json`:
```json
{
  "minimize_to_tray": true,
  "run_on_startup": false
}
```
Implemented in [`frontend/src-tauri/src/window_lifecycle.rs`](file:///c:/Users/KRISHNA%20RAO/Desktop/my_projects/CallRizerFull/frontend/src-tauri/src/window_lifecycle.rs):
- `load_app_preferences()`: Reads `%LOCALAPPDATA%\Callrizer\config.json`, defaulting safely to `minimize_to_tray: true` if absent.
- `save_app_preferences(&prefs)`: Idempotently creates `%LOCALAPPDATA%\Callrizer` and serializes preferences.
- Tauri IPC commands `get_app_preferences` and `set_app_preferences` bridge frontend settings with Rust.

### Main Window Close Interception
In [`frontend/src-tauri/src/lib.rs`](file:///c:/Users/KRISHNA%20RAO/Desktop/my_projects/CallRizerFull/frontend/src-tauri/src/lib.rs), `WindowEvent::CloseRequested` is intercepted:
```rust
main_window.on_window_event(move |event| {
    if let tauri::WindowEvent::CloseRequested { api, .. } = event {
        let prefs = window_lifecycle::load_app_preferences();
        if prefs.minimize_to_tray {
            api.prevent_close();
            let _ = win.hide();
        } else {
            window_lifecycle::trigger_app_exit(&app_h, &exit_mgr);
        }
    }
});
```

---

## 4. Multi-Window HUD Configuration

In `tauri.conf.json`, Callrizer defines independent window contexts:

```json
{
  "label": "main",
  "title": "Callrizer",
  "width": 1280,
  "height": 840,
  "minWidth": 900,
  "minHeight": 600,
  "resizable": true,
  "fullscreen": false
},
{
  "label": "hud",
  "title": "Callrizer HUD",
  "url": "index.html?window=hud",
  "width": 320,
  "height": 180,
  "resizable": false,
  "decorations": false,
  "alwaysOnTop": true,
  "transparent": true,
  "visible": false
}
```

The HUD can remain visible and update real-time telemetry on the Windows desktop even when the main Callrizer window is minimized to the system tray.

---

## 5. Clean Exit Orchestration

To prevent orphaned processes, duplicate shutdown calls, and leaked WASAPI / audio handles, `trigger_app_exit` enforces an atomic, idempotent exit sequence:

1. **Atomic Guard**: `EXIT_IN_PROGRESS.swap(true, Ordering::SeqCst)` ensures only one exit routine runs.
2. **Backend Process Shutdown**:
   - Reads session token from `%LOCALAPPDATA%\Callrizer\session.token`.
   - Sends authorized `POST http://127.0.0.1:8000/system/shutdown`.
   - The backend stops audio capture threads, shuts down transcription queues, terminates WebSocket connections, unlinks the session token, and exits Uvicorn.
   - Rust supervisor waits up to 5 seconds for child PID termination, falling back to force termination if unresponsive.
3. **Window Close & Cleanup**: Hides and closes all registered Webview windows (`main`, `hud`).
4. **Tauri Exit**: `app_handle.exit(0)` terminates the parent host process cleanly.

---

## 6. End-to-End Verification Results

### Test Suite: `verify_tray_lifecycle.py`
Verified on Windows 11 with the standalone packaged backend executable:

```
======================================================================
Callrizer Phase 7 — Prompt 3: Native System Tray & Window Lifecycle Verification
======================================================================

--- Test 1: Tauri Window Configurations (Main & HUD) ---
  [PASS] Main window configured with label 'main'
  [PASS] HUD window configured with label 'hud': HUD config: alwaysOnTop=True

--- Test 2: System Tray Menu Specifications ---
  [PASS] Tray Menu item 'Open Callrizer' (open)
  [PASS] Tray Menu item 'Show HUD' (show_hud)
  [PASS] Tray Menu item 'Hide HUD' (hide_hud)
  [PASS] Tray Menu item 'Start Audio Capture' (start_capture)
  [PASS] Tray Menu item 'Stop Audio Capture' (stop_capture)
  [PASS] Tray Menu item 'Enable Quiet Mode' (enable_quiet)
  [PASS] Tray Menu item 'Disable Quiet Mode' (disable_quiet)
  [PASS] Tray Menu item 'Settings' (settings)
  [PASS] Tray Menu item 'Exit' (exit)
  [PASS] Tray left-click toggle window visibility

--- Test 3: Persistent AppPreferences Serialization ---
  [PASS] Save & Load minimize_to_tray=True
  [PASS] Save & Load minimize_to_tray=False

--- Test 4: Tray Action Execution against Live Standalone Backend ---
  [PASS] Packaged backend startup: PID 19440
  [PASS] Tray Action: Start Audio Capture (POST /audio/start): {'active': True, ...}
  [PASS] Tray Action: Stop Audio Capture (POST /audio/stop): {'active': False, ...}
  [PASS] Tray Action: Enable Quiet Mode (PATCH /attention/preferences): quiet_mode=True
  [PASS] Tray Action: Disable Quiet Mode (PATCH /attention/preferences): quiet_mode=False

--- Test 5: Clean Exit Lifecycle & Zero Orphaned Processes ---
  [PASS] Verify initial backend process active
  [PASS] Session shutdown token presence: Token: b3ff17c5...
  [PASS] Tray Exit Action: POST /system/shutdown: {'status': 'shutting_down', ...}
  [PASS] Backend process terminated cleanly within timeout
  [PASS] Zero orphaned backend processes remaining: Remaining: []

--- Test 6: Frontend Build Artifacts for Main & HUD ---
  [PASS] Frontend dist/index.html exists
  [PASS] Frontend index.html contains bundle scripts

======================================================================
Results: 26 Passed, 0 Failed
======================================================================
```

### Full Regression Suite Results
- `verify_supervisor_lifecycle.py`: **10 / 10 Passed**
- `verify_notifications.py`: **10 / 10 Passed**
- `pytest backend/tests/ -v`: **91 / 91 Passed**
- `npm --prefix frontend run build`: **Built successfully (dist/index.html generated)**


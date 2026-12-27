# Callrizer — Windows AI Conversation Assistant

Callrizer is a privacy-first Windows desktop AI conversation assistant. It captures microphone and system audio, transcribes conversations in real time, detects questions and requests directed at the user, and presents contextual desktop notifications.

The app includes local audio capture, transcription, speaker labels, direct-address detection, a call room, and desktop alerts. For isolated Google Meet audio in Chrome, follow [Listen to this call only](docs/meet-tab-capture.md).

---

## Windows private beta

This repository contains the CallRizer v0.8.3 source. The existing [GitHub Windows beta installer](https://github.com/Raghavendra0807/CallRizer/releases/tag/v0.8.0) is v0.8.0.

The v0.8.3 build supports English calls in Google Meet through the Chrome companion. It can show a Windows alert when it detects a request addressed to you. Name recognition varies with speakers and audio. In Settings, configure your usual names and any recurring transcription spellings. Stop listening clears the app's active call data.

## Architecture Overview

```
                      +------------------------------------------+
                      |         Callrizer Desktop UI             |
                      |       (Tauri 2 + React + TS)             |
                      +--------------------+---------------------+
                                           |
                                  WebSocket / HTTP
                                (127.0.0.1:8000 strictly)
                                           |
                      +--------------------+---------------------+
                      |         Callrizer Backend                |
                      |    (Python 3.11 + FastAPI + AsyncIO)     |
                      +--------------------+---------------------+
                                           |
                [Audio and speech: WASAPI, Silero VAD, NVIDIA Parakeet,
                 CAM++ speaker clustering, deterministic alert detection]
```

### Key Principles
1. **Separation of Concerns**: Python handles all intensive audio, DSP, and AI inference tasks. React & Tauri handle desktop UI and system tray/notifications.
2. **Localhost Isolation**: The backend binds exclusively to `127.0.0.1:8000` to prevent exposure on external network interfaces.
3. **No Unnecessary Infrastructure**: Direct WebSocket/HTTP communication without requiring Docker, Redis, or microservices.

---

## Directory Structure

```text
CallRizerFull/
├── backend/
│   ├── .venv/                     # Python 3.11 virtual environment
│   ├── app/
│   │   ├── api/
│   │   │   ├── health.py          # GET /health & GET / endpoints
│   │   │   └── websocket.py       # WebSocket /ws endpoint with heartbeat & ping/pong
│   │   ├── core/
│   │   │   ├── config.py          # Pydantic Settings (HOST=127.0.0.1, PORT=8000)
│   │   │   └── logging.py         # Standardized logging configuration
│   │   ├── services/
│   │   │   └── connection_manager.py # WebSocket client tracking and broadcasting
│   │   └── main.py                # FastAPI app initialization, CORS, and routers
│   ├── tests/
│   │   ├── conftest.py            # Test fixtures
│   │   ├── test_health.py         # Health check endpoint tests
│   │   └── test_websocket.py      # WebSocket handshake & messaging tests
│   ├── requirements.txt           # Python dependencies
│   ├── run.py                     # Convenience backend runner
│   ├── pytest.ini                 # Pytest configuration
│   └── .env.example               # Backend environment template
│
├── frontend/
│   ├── src-tauri/                 # Tauri 2 native desktop configuration (Rust)
│   │   ├── capabilities/          # Tauri permission capabilities
│   │   ├── Cargo.toml
│   │   └── tauri.conf.json
│   ├── src/
│   │   ├── components/
│   │   │   ├── ConnectionBadge.tsx# Real-time connection status pill with latency
│   │   │   ├── HealthCard.tsx     # Backend service health & uptime metrics card
│   │   │   └── MessageConsole.tsx # Interactive WebSocket test console
│   │   ├── hooks/
│   │   │   └── useWebSocket.ts    # Reconnecting WebSocket hook with auto-heartbeat
│   │   ├── types/
│   │   │   └── index.ts           # Shared TypeScript interfaces
│   │   ├── App.tsx                # Main desktop dashboard layout
│   │   ├── App.css                # Polished dark theme desktop styling
│   │   └── index.css              # Global tokens and reset
│   ├── package.json
│   ├── vite.config.ts
│   └── .env.example               # Frontend environment template
│
├── .gitignore
└── README.md
```

---

## Prerequisites

- **Python 3.11+**
- **Node.js 18+** & **npm**
- *(Optional for Tauri native packaging)*: [Rust toolchain](https://www.rust-lang.org/tools/install)

---

## Installation & Running

### 1. Backend Setup & Run

Activate the existing virtual environment in PowerShell:

```powershell
# Navigate to backend
cd backend

# Activate Python 3.11 virtual environment
.\.venv\Scripts\Activate.ps1

# Install / verify dependencies
pip install -r requirements.txt

# Run the FastAPI server
python run.py
```

The backend starts on `http://127.0.0.1:8000`. You can inspect:
- Interactive API Docs: `http://127.0.0.1:8000/docs`
- Health Endpoint: `http://127.0.0.1:8000/health`
- WebSocket Endpoint: `ws://127.0.0.1:8000/ws`

### 2. Frontend Setup & Run

In a separate terminal:

```powershell
# Navigate to frontend
cd frontend

# Install Node dependencies
npm install

# Run Vite development server (browser preview)
npm run dev
```

To run as a native Tauri desktop window (requires Rust):
```powershell
npm run tauri dev
```

---

## Running Tests

Run the backend test suite:

```powershell
cd backend
.\.venv\Scripts\pytest.exe -v
```

Run frontend typecheck and production build:

```powershell
cd frontend
npm run build
```

---

## WebSocket Communication Protocol

All WebSocket frames on `/ws` are formatted as JSON:

### Client -> Server
- **Ping / Heartbeat**:
  ```json
  { "type": "ping", "payload": { "timestamp": 1730590000.0 } }
  ```
- **Query Status**:
  ```json
  { "type": "status_request", "payload": {} }
  ```
- **Echo**:
  ```json
  { "type": "echo", "payload": { "message": "hello" } }
  ```

### Server -> Client
- **Connection Established**:
  ```json
  { "type": "connection_established", "payload": { "server": "Callrizer Backend", "version": "0.7.4", "status": "ready" } }
  ```
- **Pong**:
  ```json
  { "type": "pong", "payload": { "client_timestamp": 1730590000.0, "server_timestamp": 1730590000.02 } }
  ```
- **Error Response**:
  ```json
  { "type": "error", "payload": { "error": "Invalid message format..." } }
  ```


---

## First-Run Setup & AI Model Management

Callrizer manages its offline AI models locally under `%LOCALAPPDATA%\Callrizer\models\`:

1. **Silero VAD v6** (`~1.25 MB`): Voice Activity Detection & speech boundary segmentation (bundled).
2. **faster-whisper base** (`~141 MB`): Offline speech-to-text inference with word-level timestamps (downloaded on first run).
3. **CAM++ VoxCeleb** (`~28.2 MB`): Speaker voice embedding extraction & diarization clustering (optional enhancement).

### Model Management Architecture
- **Safety First**: Downloads are streamed into isolated temporary staging files (`.tmp` / staging directories) and validated before atomic movement.
- **Strict Taxonomy**: Models progress across `not_downloaded` ➔ `downloading` ➔ `downloaded` ➔ `loading` ➔ `ready` (or `failed`).
- **Disk Space Verification**: Verifies free storage with a 50 MB safety margin before starting downloads.
- **Fault Tolerance**: If the optional diarization model fails or is omitted, transcription and audio capture remain completely operational.
- **First-Run Setup UI**: A dedicated onboarding modal guides new users through model installation with real-time download and initialization progress.

---

## Windows Production Release & Packaging

Callrizer provides an automated release pipeline to build and package standalone Windows distributions without requiring users to install Python or Node.js.

### 1. Build Production Release Package

Run the master Windows release script in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File build_windows_release.ps1
```

The script automatically:
1. Validates build tools (`Python 3.11`, `Node.js`, `npm`, `Cargo`, `makensis`).
2. Packages the standalone Python backend with PyInstaller (`backend/dist/callrizer-backend/`, 323 MB, 356 files).
3. Compiles the React 19 / TypeScript frontend (`frontend/dist/`).
4. Stages the production layout in `dist/release/Callrizer-v0.7.4/`.
5. Generates the automated installer script `dist/installer/Install-Callrizer.ps1` and portable distribution archive `dist/installer/Callrizer-Windows-v0.7.4.zip`.

### 2. Install Callrizer on Windows

To install Callrizer for the current user (per-user installation to `%LOCALAPPDATA%\Programs\Callrizer` without UAC administrator prompts):

```powershell
powershell -ExecutionPolicy Bypass -File dist\installer\Install-Callrizer.ps1
```

This creates:
- Application binaries at `%LOCALAPPDATA%\Programs\Callrizer\`
- Start Menu shortcut: `Start Menu\Programs\Callrizer\Callrizer.lnk`
- Desktop shortcut: `Desktop\Callrizer.lnk`
- Uninstaller: `%LOCALAPPDATA%\Programs\Callrizer\Uninstall.ps1`

### 3. Uninstall Callrizer

Run the uninstaller script or shortcut:

```powershell
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Programs\Callrizer\Uninstall.ps1"
```

*Note: The uninstaller cleans up application binaries and shortcuts while safely preserving user models (`%LOCALAPPDATA%\Callrizer\models`) and logs. To completely purge user models and logs as well, pass the `-PurgeData` flag.*

## Current usage

Run the backend with Python 3.11 from the backend virtual environment, then open the frontend with the existing Vite development command.

```powershell
cd backend
.\.venv\Scripts\python.exe run.py
```

In a second terminal, run the UI.

```powershell
cd frontend
npm.cmd run dev
```

Open http://127.0.0.1:1420. In Settings, enter the name and nicknames callers use for you. Open Speech models to download and initialize the required speech assets. Select the same output device used by your meeting. Start listening in the Call room. Rename detected speakers in Transcript to put their names on future alerts.

The Windows beta transcribes English on-device with NVIDIA Parakeet TDT v2 INT8. Initial setup downloads about 630 MiB for Parakeet and verifies the assets before opening them. Set your preferred name and the aliases people use on calls. CallRizer supplies these locally to the recognizer when decoding incoming audio. Silero detects speech and CAM++ clusters speakers. The Parakeet ONNX conversion is distributed under CC BY 4.0. [NVIDIA model](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) · [Sherpa-ONNX conversion](https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8)

Identity and alert preferences are saved in the local Callrizer preferences.json. Conversation events are session memory. Windows desktop mode adds the always-on-top floating monitor, tray controls, and native notifications.

**Stop listening** stops both audio streams and clears CallRizer's audio buffers, transcripts, questions, tasks, alerts, and speaker state. The desktop pop-up clears with the session. Fallback system notifications use generic text so the notification history carries no conversation excerpts. Call audio is processed on-device. Model setup can download model files, and the app keeps local preferences and diagnostic logs.

The packaged desktop backend listens on loopback only. The desktop launches it with a fresh credential for the HTTP API and WebSocket, held in process memory. The separate shutdown credential still uses the existing local token file. The standalone development backend still supports the Vite development page. These protections limit app and browser access to live data. A compromised Windows account or operating system can still capture speech or read live application state.

Windows 10/11 is the current target. Calls from Zoom, Teams, Google Meet in a Windows browser, and WhatsApp Desktop can be captured when they play through the selected output. These candidates need individual live-call verification. Other audio on that output can also be captured. Speaker names require assignment within CallRizer.

For a directed question, request, or handoff, CallRizer waits three seconds from the end of the caller’s speech by default. In **Settings → Alert behavior**, choose zero to five seconds of extra wait. Speech recognition and alert rendering still take time. By default, local microphone speech does not suppress alerts. If you enable this option, room speech and speech while muted in the meeting can suppress an alert. A mention like “Raghav checked the logs” stays quiet.

Use a headset for the first test. Select the same call output in CallRizer and the meeting app, then check the incoming sound indicator in the Call room. Route other applications to a different output in Windows Volume mixer to isolate the meeting. Use **Name callers** after they speak to replace generic labels for that session. Turn on **Hide names and quotes in pop-ups and the floating monitor** when sharing your whole desktop. These controls do not hide the Call room or transcript if you share those windows directly. Recognition accuracy and visible alert delay still need live-call measurement.

Build the backend with package_backend.ps1, then build the desktop installer with npm.cmd run tauri build -- --bundles nsis from frontend. The native installer is emitted beneath frontend/src-tauri/target/release/bundle/nsis.

For an initial commercial pilot, measure missed directed questions, false alerts per hour, and p95 delay from the end of a question to a visible alert. A paid support-team pilot can lead to per-seat licensing. WhatsApp Business Calling providers are potential integration partners.

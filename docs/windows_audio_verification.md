# Windows Hardware Audio Verification Procedure

This guide details the procedure for verifying the **Callrizer Phase 1 Dual Audio Capture Engine** on physical Windows hardware.

---

## 1. Prerequisites

1. Operating System: Windows 10 or 11 (64-bit).
2. Hardware:
   - A physical microphone (internal microphone array or USB headset).
   - An active output device (internal speakers, 3.5mm jack, or USB/Bluetooth headphones).
3. Backend virtual environment active with installed requirements (`SoundCard`, `cffi`, `numpy`, `fastapi`, `uvicorn`).

---

## 2. Automated Test Suite Verification

Run the full automated test suite (including unit tests with mocked devices, ring buffer tests, API endpoint tests, and WebSocket event tests):

```powershell
backend\.venv\Scripts\pytest backend\tests -v
```

Expected output: All 14 tests pass (`14 passed`).

---

## 3. Dedicated Windows Hardware CLI Verification

Run the hardware verification script:

```powershell
$env:PYTHONPATH="backend"
backend\.venv\Scripts\python.exe backend\verify_audio.py
```

### Verification Checklist:
1. **Device Enumeration**:
   - Lists physical microphone(s) and marks OS default device.
   - Lists output speaker(s) and marks OS default device.
   - Loopback endpoints are cleanly excluded from the physical microphone list.
2. **Dual Stream Initiation**:
   - `audio_manager.start()` initializes worker threads for both microphone and system audio loopback without blocking the main thread.
3. **Continuous Audio Capture (5 seconds)**:
   - Live telemetry output reports elapsed time, Microphone dB / RMS, and System Audio dB / RMS.
   - Speaking into the microphone causes `Mic dB` and `Mic RMS` values to rise above baseline (-60 dB / 0.0%).
   - Playing an audio track, YouTube video, or notification sound causes `Sys dB` and `Sys RMS` values to rise.
4. **Clean Stream Termination**:
   - Both capture threads exit cleanly within 100–200 ms.
   - Buffer report confirms captured chunks: `40–50 chunks (~4.5s audio)` stored in memory.
   - Status reports `StreamState.STOPPED` and `active: False`.

---

## 4. Full-Stack End-to-End Live Verification (FastAPI + Tauri/React)

### Step 4.1: Start the Backend Server
```powershell
cd backend
.\.venv\Scripts\python run.py
```
*Backend listens strictly on `http://127.0.0.1:8000`.*

### Step 4.2: Inspect REST Endpoints via PowerShell / curl
- **Devices**:
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:8000/audio/devices" | ConvertTo-Json -Depth 4
  ```
- **Capture Status**:
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:8000/audio/status" | ConvertTo-Json -Depth 4
  ```
- **Start Capture**:
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:8000/audio/start" -Method Post -ContentType "application/json" -Body "{}" | ConvertTo-Json -Depth 4
  ```
- **Stop Capture**:
  ```powershell
  Invoke-RestMethod -Uri "http://127.0.0.1:8000/audio/stop" -Method Post | ConvertTo-Json -Depth 4
  ```

### Step 4.3: Live UI Verification
1. Start the frontend:
   ```powershell
   cd frontend
   npm run dev
   ```
2. Open the desktop app or browser (`http://localhost:5173`).
3. Observe:
   - **Connection Badge**: Shows `Connected` with live WebSocket ping latency.
   - **Device Selectors**: Shows populated dropdowns for Microphone Input and System Output.
   - **Start Dual Audio Capture**:
     - Click **Start Dual Audio Capture**.
     - Observe glowing red `● CAPTURING LIVE` indicator.
     - Speak into microphone: watch Microphone VU meter dynamically respond in real-time.
     - Play a YouTube video or audio file: watch System Audio Loopback VU meter respond independently.
     - Observe WebSocket message log console displaying real-time `audio_status` and throttled `audio_level` payloads.
   - **Stop Audio Capture**:
     - Click **Stop Audio Capture**.
     - Recording indicator turns off, VU meters return to 0%, and status returns to `STOPPED`.


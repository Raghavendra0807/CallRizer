# Windows Hardware Speech Transcription Verification Procedure

This guide details the verification procedure for the **Callrizer Phase 2 Real-Time Speech Transcription Engine** on physical Windows hardware.

---

## 1. Prerequisites

1. **Operating System**: Windows 10 or 11 (64-bit).
2. **Audio Hardware**:
   - Active physical microphone (built-in Realtek array or USB headset).
   - Active output speaker / headphones (WASAPI loopback endpoint).
3. **Python Environment**:
   - Python 3.11 with `backend/.venv` activated.
   - Installed dependencies: `SoundCard`, `cffi`, `faster-whisper`, `onnxruntime`, `numpy`, `fastapi`, `uvicorn`.
4. **Pre-Cached Whisper Models**:
   - `tiny` and `base` models are pre-cached in `~/.cache/huggingface/hub/` for 100% offline local inference.

---

## 2. Automated Test Suite Execution

Run the complete automated test suite (25 tests covering Phase 0, Phase 1, and Phase 2):

```powershell
backend\.venv\Scripts\pytest backend\tests -v
```

Expected result:
```
25 passed in ~0.9s
```

All unit tests use mocked inference and mock audio devices so they run with zero hardware dependency.

---

## 3. Dedicated Hardware CLI Transcription Verification

Execute the dedicated hardware test script:

```powershell
$env:PYTHONPATH="backend"
backend\.venv\Scripts\python.exe backend\verify_transcription.py
```

### Verification Checklist:
1. **Device Enumeration**:
   - Discovers physical microphone(s) and output speakers.
2. **Dual Capture & Transcription Startup**:
   - `audio_manager` starts capturing 16 kHz mono Float32 audio on both microphone and WASAPI loopback.
   - `transcription_manager` initializes Silero VAD (ONNX) and faster-whisper.
   - Two independent `StreamProcessor` worker threads (`microphone` and `system_audio`) begin consuming from the bounded chunk queues.
3. **Live Speech & Silence Testing**:
   - **Silence Behavior**: While nobody is speaking, Silero VAD reports speech probability < 0.1 and **no** Whisper inference requests are made, keeping CPU usage near zero.
   - **Speech Detection**: When you speak into the microphone (e.g. *"Callrizer is transcribing in real time"*), Silero VAD triggers utterance accumulation. When speech pauses for >600ms, the segment is transcribed by faster-whisper.
   - **System Audio Detection**: When you play meeting audio or a YouTube video through the speakers, the loopback stream captures and transcribes remote speech independently with `[MEETING (SYS)]` attribution.
4. **Clean Teardown**:
   - Stopping transcription and audio capture releases worker threads and closes all WASAPI endpoints within ~200 ms.
   - Final report outputs segments processed, speech duration, and average latency.

---

## 4. End-to-End Desktop UI Verification (FastAPI + React Desktop App)

### Step 4.1: Start the Backend Service
```powershell
cd backend
.\.venv\Scripts\python run.py
```
*Backend listens strictly on `http://127.0.0.1:8000`.*

### Step 4.2: Start the Tauri / React Desktop Frontend
```powershell
cd frontend
npm run dev
```
Open `http://localhost:5173` in your browser or launch through Tauri.

### Step 4.3: Interactive Verification Steps
1. **Header & Status**:
   - Brand tag shows `Phase 2`.
   - Connection badge shows `Connected` with live WebSocket ping latency.
2. **Audio Capture Panel**:
   - Click **Start Dual Audio Capture**.
   - Speak into the microphone: verify microphone VU meter bar deflects.
   - Play audio through speakers: verify system output VU meter bar deflects independently.
3. **Live Transcription Panel**:
   - Choose Model (default: `Base (~145 MB, Recommended)`) and Language (`Auto-Detect` or `English`).
   - Click **▶ Start Transcription**.
   - Observe the green `● TRANSCRIBING` badge illuminate.
   - Speak into your microphone:
     - Observe recognized speech appear in a distinct **You (Microphone)** indigo card with formatted time, language tag, and confidence score.
   - Play a video or meeting recording through your computer speakers:
     - Observe remote speech appear in an emerald **Participant (System Audio)** card.
   - Verify that segments are appended chronologically and without duplicate entries.
   - Click **📋 Copy** to copy all transcripts to clipboard.
   - Click **⏹ Stop Transcription**: observe transcription workers stop while audio capture remains active.


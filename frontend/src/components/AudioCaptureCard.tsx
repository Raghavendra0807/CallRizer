import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import {
  AudioDeviceListResponse,
  AudioLevelData,
  AudioStatusResponse,
  StreamState,
  SystemInfoResponse,
  WebSocketMessage,
} from '../types';
import { MicIcon, RefreshIcon, SpeakerIcon } from './Icons';

interface AudioCaptureCardProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  selectedMic: string;
  selectedSpk: string;
  setSelectedMic: (id: string) => void;
  setSelectedSpk: (id: string) => void;
  systemInfo?: SystemInfoResponse | null;
}

export function AudioCaptureCard({
  httpUrl,
  subscribe,
  selectedMic,
  selectedSpk,
  setSelectedMic,
  setSelectedSpk,
  systemInfo,
}: AudioCaptureCardProps) {
  const [devices, setDevices] = useState<AudioDeviceListResponse | null>(null);

  const [captureStatus, setCaptureStatus] = useState<AudioStatusResponse>({
    active: false,
    microphone: { state: 'idle', sample_rate: 16000, channels: 1 },
    system_audio: { state: 'idle', sample_rate: 16000, channels: 1 },
  });

  const [micLevel, setMicLevel] = useState<AudioLevelData>({ rms: 0, peak: 0, db: -60 });
  const [sysLevel, setSysLevel] = useState<AudioLevelData>({ rms: 0, peak: 0, db: -60 });
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Fetch available devices
  const fetchDevices = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/audio/devices`);
      if (!res.ok) {
        throw new Error(`Failed to fetch audio devices (${res.status})`);
      }
      const data: AudioDeviceListResponse = await res.json();
      setDevices(data);

      // Select default devices if none currently chosen
      if (data.default_microphone_id && !selectedMic) {
        setSelectedMic(data.default_microphone_id);
      } else if (data.microphones.length > 0 && !selectedMic) {
        setSelectedMic(data.microphones[0].id);
      }

      if (data.default_speaker_id && !selectedSpk) {
        setSelectedSpk(data.default_speaker_id);
      } else if (data.speakers.length > 0 && !selectedSpk) {
        setSelectedSpk(data.speakers[0].id);
      }
    } catch (err: any) {
      console.error('Error fetching audio devices:', err);
      setErrorMsg(err?.message || 'Failed to enumerate audio devices');
    }
  }, [httpUrl, selectedMic, selectedSpk, setSelectedMic, setSelectedSpk]);

  // Fetch initial capture status
  const fetchStatus = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/audio/status`);
      if (res.ok) {
        const data: AudioStatusResponse = await res.json();
        setCaptureStatus(data);
      }
    } catch (err: any) {
      console.warn('Could not fetch initial audio status:', err);
    }
  }, [httpUrl]);

  // Handle Start Capture
  const handleStart = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await localFetch(`${httpUrl}/audio/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          microphone_id: selectedMic || null,
          speaker_id: selectedSpk || null,
          sample_rate: 16000,
        }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData?.detail || `Start capture failed (${res.status})`);
      }

      const data: AudioStatusResponse = await res.json();
      setCaptureStatus(data);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Error starting capture');
    } finally {
      setLoading(false);
    }
  };

  // Handle Stop Capture
  const handleStop = async () => {
    setLoading(true);
    try {
      const res = await localFetch(`${httpUrl}/audio/stop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        throw new Error(errData?.detail || `Stop capture failed (${res.status})`);
      }

      const data: AudioStatusResponse = await res.json();
      setCaptureStatus(data);
      setMicLevel({ rms: 0, peak: 0, db: -60 });
      setSysLevel({ rms: 0, peak: 0, db: -60 });
    } catch (err: any) {
      setErrorMsg(err?.message || 'Error stopping capture');
    } finally {
      setLoading(false);
    }
  };

  // Subscribe to real-time WebSocket events
  useEffect(() => {
    const unsubscribe = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'audio_status' && msg.payload) {
        setCaptureStatus(msg.payload as AudioStatusResponse);
      } else if (msg.type === 'audio_level' && msg.payload) {
        if (msg.payload.microphone) {
          setMicLevel(msg.payload.microphone);
        }
        if (msg.payload.system_audio) {
          setSysLevel(msg.payload.system_audio);
        }
      } else if (msg.type === 'audio_error' && msg.payload) {
        setErrorMsg(`${msg.payload.stream?.toUpperCase() || 'AUDIO'}: ${msg.payload.error}`);
      }
    });

    return () => {
      unsubscribe();
    };
  }, [subscribe]);

  // Initial load
  useEffect(() => {
    fetchDevices();
    fetchStatus();
  }, [fetchDevices, fetchStatus]);

  // Helper for status badge class
  const getBadgeClass = (state: StreamState) => {
    switch (state) {
      case 'running':
        return 'stream-badge-running';
      case 'starting':
        return 'stream-badge-starting';
      case 'error':
        return 'stream-badge-error';
      default:
        return 'stream-badge-idle';
    }
  };

  // Convert dB (-60 to 0) to percentage (0 to 100)
  const dbToPercent = (db: number) => {
    const clamped = Math.max(-60, Math.min(0, db));
    return Math.round(((clamped + 60) / 60) * 100);
  };

  return (
    <div className={`card audio-card ${captureStatus.active ? 'audio-card-active' : ''}`}>
      {/* Header */}
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><MicIcon size={17} /></span>
          <div>
            <h3>Audio devices</h3>
            <span className="card-subtitle">
              {systemInfo?.audio_backend_label || 'Microphone & system audio input'}
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {captureStatus.active ? (
            <span className="recording-indicator">
              <span className="recording-dot"></span>
              Capturing
            </span>
          ) : (
            <span className="phase-pill">Ready</span>
          )}

          <button
            type="button"
            className="btn-icon"
            onClick={() => void fetchDevices()}
            disabled={loading || captureStatus.active}
            aria-label="Refresh audio hardware devices"
            title="Refresh audio hardware devices"
          >
            <RefreshIcon size={14} />
          </button>
        </div>
      </div>

      <div className="card-body">
        {/* Error notification banner */}
        {errorMsg && (
          <div className="status-banner banner-error" style={{ marginBottom: '14px' }}>
            <span className="banner-icon">⚠️</span>
            <div className="banner-text">
              <strong>Audio Capture Alert</strong>
              <p>{errorMsg}</p>
            </div>
            <button className="btn-icon" onClick={() => setErrorMsg(null)} title="Dismiss">
              ✕
            </button>
          </div>
        )}

        {/* Device Selection Grid */}
        <div className="audio-devices-grid">
          {/* Microphone Selector */}
          <div className="device-select-group">
            <label className="device-label" htmlFor="audio-mic-select">
              <MicIcon size={14} />
              <span>Microphone input</span>
            </label>
            <select
              id="audio-mic-select"
              name="audio-mic-select"
              className="device-select"
              value={selectedMic}
              onChange={(e) => setSelectedMic(e.target.value)}
              disabled={captureStatus.active || loading}
            >
              {devices?.microphones.map((mic) => (
                <option key={mic.id} value={mic.id}>
                  {mic.name} {mic.is_default ? '(Default)' : ''}
                </option>
              ))}
              {(!devices || devices.microphones.length === 0) && (
                <option value="">No microphones detected</option>
              )}
            </select>
          </div>

          {/* System Audio Output Selector */}
          <div className="device-select-group">
            <label className="device-label" htmlFor="audio-spk-select">
              <SpeakerIcon size={14} />
              <span>Call output device</span>
            </label>
            <select
              id="audio-spk-select"
              name="audio-spk-select"
              className="device-select"
              value={selectedSpk}
              onChange={(e) => setSelectedSpk(e.target.value)}
              disabled={captureStatus.active || loading}
            >
              {devices?.speakers.map((spk) => (
                <option key={spk.id} value={spk.id}>
                  {spk.name} {spk.is_default ? '(Default)' : ''}
                </option>
              ))}
              {(!devices || devices.speakers.length === 0) && (
                <option value="">No output speakers detected</option>
              )}
            </select>
          </div>
        </div>
        <p className="helper-copy">
          {systemInfo?.audio_isolation_hint ||
            'Choose the same output device used by your meeting app, or use the Chrome Google Meet companion to capture a single call tab.'}
        </p>

        {/* Stream Telemetry & Live Audio Meters */}
        <div className="streams-container">
          {/* Microphone Stream Panel */}
          <div className="stream-panel">
            <div className="stream-header">
              <div className="stream-info">
                <span className="stream-title">Microphone Stream</span>
                <span className="stream-sub">User voice (Mono, 16 kHz)</span>
              </div>
              <span className={`stream-badge ${getBadgeClass(captureStatus.microphone.state)}`}>
                {captureStatus.microphone.state.toUpperCase()}
              </span>
            </div>

            {captureStatus.microphone.error && (
              <div className="stream-error-notice">
                {captureStatus.microphone.error}
              </div>
            )}

            {/* VU Meter */}
            <div className="vu-meter-container">
              <div className="vu-meter-track">
                <div
                  className="vu-meter-bar vu-mic"
                  style={{ width: `${dbToPercent(micLevel.db)}%` }}
                ></div>
              </div>
              <div className="vu-meta">
                <span className="vu-db">{micLevel.db.toFixed(1)} dB</span>
                <span className="vu-rms">RMS: {(micLevel.rms * 100).toFixed(1)}%</span>
              </div>
            </div>
          </div>

          {/* System Audio Loopback Stream Panel */}
          <div className="stream-panel">
            <div className="stream-header">
              <div className="stream-info">
                <span className="stream-title">System Audio Loopback</span>
                <span className="stream-sub">Meeting audio (Mono, 16 kHz)</span>
              </div>
              <span className={`stream-badge ${getBadgeClass(captureStatus.system_audio.state)}`}>
                {captureStatus.system_audio.state.toUpperCase()}
              </span>
            </div>

            {captureStatus.system_audio.error && (
              <div className="stream-error-notice">
                {captureStatus.system_audio.error}
              </div>
            )}

            {/* VU Meter */}
            <div className="vu-meter-container">
              <div className="vu-meter-track">
                <div
                  className="vu-meter-bar vu-sys"
                  style={{ width: `${dbToPercent(sysLevel.db)}%` }}
                ></div>
              </div>
              <div className="vu-meta">
                <span className="vu-db">{sysLevel.db.toFixed(1)} dB</span>
                <span className="vu-rms">RMS: {(sysLevel.rms * 100).toFixed(1)}%</span>
              </div>
            </div>
          </div>
        </div>

        {/* Action Controls */}
        <div className="audio-actions">
          {!captureStatus.active ? (
            <button
              className="btn btn-primary btn-capture-start"
              onClick={handleStart}
              disabled={loading}
            >
              <span className="btn-icon-symbol">▶</span>
              <span>{loading ? 'Starting...' : 'Start Dual Audio Capture'}</span>
            </button>
          ) : (
            <button
              className="btn btn-danger btn-capture-stop"
              onClick={handleStop}
              disabled={loading}
            >
              <span className="btn-icon-symbol">⏹</span>
              <span>{loading ? 'Stopping...' : 'Stop Audio Capture'}</span>
            </button>
          )}
        </div>
      </div>

      <div className="card-footer">
        <span>In-memory ring buffer · No audio written to disk</span>
        <span>16 kHz mono processing</span>
      </div>
    </div>
  );
}


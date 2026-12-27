import { localFetch } from '../services/localConnection';
import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Speaker,
  TranscriptSegment,
  TranscriptionMetricsPayload,
  TranscriptionStatusResponse,
  WebSocketMessage,
} from '../types';

interface TranscriptPanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
}

const SPEAKER_COLORS: Record<string, { bg: string; border: string; text: string; glow: string }> = {
  user: {
    bg: 'rgba(99, 102, 241, 0.15)',
    border: 'rgba(99, 102, 241, 0.5)',
    text: '#818cf8',
    glow: 'rgba(99, 102, 241, 0.3)',
  },
  speaker_1: {
    bg: 'rgba(6, 182, 212, 0.15)',
    border: 'rgba(6, 182, 212, 0.5)',
    text: '#22d3ee',
    glow: 'rgba(6, 182, 212, 0.3)',
  },
  speaker_2: {
    bg: 'rgba(16, 185, 129, 0.15)',
    border: 'rgba(16, 185, 129, 0.5)',
    text: '#34d399',
    glow: 'rgba(16, 185, 129, 0.3)',
  },
  speaker_3: {
    bg: 'rgba(245, 158, 11, 0.15)',
    border: 'rgba(245, 158, 11, 0.5)',
    text: '#fbbf24',
    glow: 'rgba(245, 158, 11, 0.3)',
  },
  speaker_4: {
    bg: 'rgba(244, 63, 94, 0.15)',
    border: 'rgba(244, 63, 94, 0.5)',
    text: '#fb7185',
    glow: 'rgba(244, 63, 94, 0.3)',
  },
  speaker_5: {
    bg: 'rgba(168, 85, 247, 0.15)',
    border: 'rgba(168, 85, 247, 0.5)',
    text: '#c084fc',
    glow: 'rgba(168, 85, 247, 0.3)',
  },
  unknown: {
    bg: 'rgba(148, 163, 184, 0.15)',
    border: 'rgba(148, 163, 184, 0.4)',
    text: '#94a3b8',
    glow: 'rgba(148, 163, 184, 0.2)',
  },
};

function getSpeakerStyle(speakerId?: string | null) {
  if (!speakerId) return SPEAKER_COLORS['unknown'];
  if (SPEAKER_COLORS[speakerId]) return SPEAKER_COLORS[speakerId];
  // Deterministic fallback color based on hash
  const keys = ['speaker_1', 'speaker_2', 'speaker_3', 'speaker_4', 'speaker_5'];
  let hash = 0;
  for (let i = 0; i < speakerId.length; i++) {
    hash = (hash << 5) - hash + speakerId.charCodeAt(i);
    hash |= 0;
  }
  const idx = Math.abs(hash) % keys.length;
  return SPEAKER_COLORS[keys[idx]];
}

export function TranscriptPanel({ httpUrl, subscribe, sendMessage }: TranscriptPanelProps) {
  const [transcripts, setTranscripts] = useState<TranscriptSegment[]>([]);
  const [speakers, setSpeakers] = useState<Record<string, Speaker>>({
    user: {
      id: 'user',
      display_name: 'You',
      is_local_user: true,
      first_seen: Date.now() / 1000,
      last_seen: Date.now() / 1000,
      total_duration: 0,
      segment_count: 0,
      attribution_method: 'user_stream',
    },
  });

  const [status, setStatus] = useState<TranscriptionStatusResponse>({
    active: false,
    microphone: { state: 'stopped', source: 'microphone', model: 'base' },
    system_audio: { state: 'stopped', source: 'system_audio', model: 'base' },
    model_size: 'base',
    device: 'cpu',
    compute_type: 'int8',
  });

  const [metrics, setMetrics] = useState<TranscriptionMetricsPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [autoScroll, setAutoScroll] = useState<boolean>(true);

  // Inline rename state
  const [editingSpeakerId, setEditingSpeakerId] = useState<string | null>(null);
  const [editNameValue, setEditNameValue] = useState<string>('');
  const [savingSpeaker, setSavingSpeaker] = useState<boolean>(false);
  const [showWordsForSegment, setShowWordsForSegment] = useState<string | null>(null);

  const streamRef = useRef<HTMLDivElement | null>(null);

  // Fetch initial speakers
  const fetchSpeakers = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/speakers`);
      if (res.ok) {
        const list: Speaker[] = await res.json();
        setSpeakers((prev) => {
          const next = { ...prev };
          list.forEach((s) => {
            next[s.id] = s;
          });
          return next;
        });
      }
    } catch (err: any) {
      console.warn('Could not fetch speakers:', err);
    }
  }, [httpUrl]);

  // Fetch initial status
  const fetchStatus = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/transcription/status`);
      if (res.ok) {
        const data: TranscriptionStatusResponse = await res.json();
        setStatus(data);
      }
    } catch (err: any) {
      console.warn('Could not fetch initial transcription status:', err);
    }
  }, [httpUrl]);

  // Fetch metrics
  const fetchMetrics = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/transcription/metrics`);
      if (res.ok) {
        const data = await res.json();
        setMetrics(data);
      }
    } catch {
      // Ignore background metrics poll errors
    }
  }, [httpUrl]);

  // Start transcription
  const handleStart = async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const res = await localFetch(`${httpUrl}/transcription/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model_size: 'parakeet', language: 'en' }),
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Start transcription failed (${res.status})`);
      }

      const data: TranscriptionStatusResponse = await res.json();
      setStatus(data);
      fetchSpeakers();
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to start transcription');
    } finally {
      setLoading(false);
    }
  };

  // Stop transcription
  const handleStop = async () => {
    setLoading(true);
    try {
      const res = await localFetch(`${httpUrl}/transcription/stop`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err?.detail || `Stop transcription failed (${res.status})`);
      }

      const data: TranscriptionStatusResponse = await res.json();
      setStatus(data);
    } catch (err: any) {
      setErrorMsg(err?.message || 'Failed to stop transcription');
    } finally {
      setLoading(false);
    }
  };

  // Clear transcripts
  const handleClear = () => {
    setTranscripts([]);
  };

  // Start editing speaker name
  const handleStartRename = (speakerId: string, currentName: string) => {
    setEditingSpeakerId(speakerId);
    setEditNameValue(currentName);
  };

  // Submit renamed speaker name
  const handleSaveRename = async (speakerId: string) => {
    const trimmed = editNameValue.trim();
    if (!trimmed) {
      setEditingSpeakerId(null);
      return;
    }

    setSavingSpeaker(true);
    try {
      // 1. Try REST PATCH first
      const res = await localFetch(`${httpUrl}/speakers/${speakerId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ display_name: trimmed }),
      });

      if (res.ok) {
        const updated: Speaker = await res.json();
        setSpeakers((prev) => ({
          ...prev,
          [speakerId]: updated,
        }));
      }

      // 2. Also send via WebSocket if available for full consistency
      if (sendMessage) {
        sendMessage({
          type: 'speaker_rename',
          payload: { speaker_id: speakerId, display_name: trimmed },
        });
      }

      // 3. Immediately reflect across rendered segments
      setTranscripts((prev) =>
        prev.map((seg) =>
          seg.speaker_id === speakerId
            ? { ...seg, speaker_display_name: trimmed }
            : seg
        )
      );

      setEditingSpeakerId(null);
    } catch (err: any) {
      setErrorMsg(`Failed to rename speaker: ${err?.message}`);
    } finally {
      setSavingSpeaker(false);
    }
  };

  // Cancel renaming
  const handleCancelRename = () => {
    setEditingSpeakerId(null);
    setEditNameValue('');
  };

  // WebSocket message subscription
  useEffect(() => {
    const unsubscribe = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'transcript_final' && msg.payload) {
        const segment = msg.payload as TranscriptSegment;
        setTranscripts((prev) => {
          if (prev.some((item) => item.id === segment.id)) {
            return prev;
          }
          return [...prev, segment];
        });

        // Update speaker counters
        if (segment.speaker_id) {
          setSpeakers((prev) => {
            const current = prev[segment.speaker_id!];
            if (!current) {
              return {
                ...prev,
                [segment.speaker_id!]: {
                  id: segment.speaker_id!,
                  display_name: segment.speaker_display_name || segment.speaker_id!,
                  is_local_user: segment.source === 'microphone',
                  first_seen: segment.start_time,
                  last_seen: segment.end_time,
                  total_duration: segment.duration,
                  segment_count: 1,
                  attribution_method: segment.source === 'microphone' ? 'user_stream' : 'cluster',
                },
              };
            }
            return {
              ...prev,
              [segment.speaker_id!]: {
                ...current,
                segment_count: current.segment_count + 1,
                total_duration: roundFloat(current.total_duration + segment.duration),
                last_seen: segment.end_time,
              },
            };
          });
        }
      } else if (msg.type === 'speaker_detected' && msg.payload) {
        const spk = msg.payload as Speaker;
        setSpeakers((prev) => ({
          ...prev,
          [spk.id]: spk,
        }));
      } else if (msg.type === 'speaker_updated' && msg.payload) {
        const spk = msg.payload as Speaker;
        setSpeakers((prev) => ({
          ...prev,
          [spk.id]: spk,
        }));
        // Update all existing transcript segments
        setTranscripts((prev) =>
          prev.map((seg) =>
            seg.speaker_id === spk.id
              ? { ...seg, speaker_display_name: spk.display_name }
              : seg
          )
        );
      } else if (msg.type === 'speakers_response' && msg.payload?.speakers) {
        const list = msg.payload.speakers as Speaker[];
        setSpeakers((prev) => {
          const next = { ...prev };
          list.forEach((s) => {
            next[s.id] = s;
          });
          return next;
        });
      } else if (msg.type === 'transcription_status' && msg.payload) {
        setStatus(msg.payload as TranscriptionStatusResponse);
      } else if (msg.type === 'transcription_metrics' && msg.payload) {
        setMetrics(msg.payload as TranscriptionMetricsPayload);
      } else if (msg.type === 'transcription_error' && msg.payload) {
        setErrorMsg(`[${msg.payload.source?.toUpperCase()}]: ${msg.payload.error}`);
      }
    });

    return () => {
      unsubscribe();
    };
  }, [subscribe, sendMessage]);

  // Initial load
  useEffect(() => {
    fetchStatus();
    fetchMetrics();
    fetchSpeakers();
  }, [fetchStatus, fetchMetrics, fetchSpeakers]);

  // Auto-scroll when new transcripts arrive
  useEffect(() => {
    if (autoScroll && streamRef.current) {
      streamRef.current.scrollTop = streamRef.current.scrollHeight;
    }
  }, [transcripts, autoScroll]);

  const totalSegments = transcripts.length;
  const avgLatency =
    metrics && (metrics.microphone?.avg_latency_ms || metrics.system_audio?.avg_latency_ms)
      ? Math.round(
          ((metrics.microphone?.avg_latency_ms || 0) +
            (metrics.system_audio?.avg_latency_ms || 0)) /
            (metrics.microphone?.segments_processed && metrics.system_audio?.segments_processed
              ? 2
              : 1)
        )
      : null;

  const speakerList = Object.values(speakers);

  return (
    <div className={`card transcript-card ${status.active ? 'transcript-card-active' : ''}`}>
      {/* Header */}
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon">👥</span>
          <div>
            <h3>Conversation transcript</h3>
            <span className="card-subtitle">
              Rename a speaker to use their name in future alerts.
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          {status.active ? (
            <span className="recording-indicator" style={{ background: 'rgba(16, 185, 129, 0.15)', color: '#34d399', borderColor: 'rgba(16, 185, 129, 0.35)' }}>
              <span className="recording-dot" style={{ backgroundColor: '#10b981', boxShadow: '0 0 10px #10b981' }}></span>
              ACTIVE
            </span>
          ) : (
            <span className="phase-pill">Stopped</span>
          )}
        </div>
      </div>

      <div className="card-body">
        {/* Error notification banner */}
        {errorMsg && (
          <div className="status-banner banner-error" style={{ marginBottom: '12px' }}>
            <span className="banner-icon">⚠️</span>
            <div className="banner-text">
              <strong>Engine Alert</strong>
              <p>{errorMsg}</p>
            </div>
            <button className="btn-icon" onClick={() => setErrorMsg(null)} title="Dismiss">
              ✕
            </button>
          </div>
        )}

        {/* Configuration Controls Bar */}
        <div className="transcription-controls-bar">
          <p className="control-inline">English · On-device transcription</p>

          {/* Action buttons */}
          <div className="action-row">
            {!status.active ? (
              <button
                className="btn btn-primary btn-transcribe-start"
                onClick={handleStart}
                disabled={loading}
              >
                <span>{loading ? 'Starting...' : '▶ Start Transcription'}</span>
              </button>
            ) : (
              <button
                className="btn btn-danger btn-transcribe-stop"
                onClick={handleStop}
                disabled={loading}
              >
                <span>{loading ? 'Stopping...' : '⏹ Stop Transcription'}</span>
              </button>
            )}

            <button
              className="btn-icon-labeled"
              onClick={handleClear}
              disabled={transcripts.length === 0}
              title="Clear all transcripts"
            >
              🗑️ Clear
            </button>

            <button
              className={`btn-icon-labeled ${autoScroll ? 'btn-active' : ''}`}
              onClick={() => setAutoScroll(!autoScroll)}
              title="Toggle automatic scrolling"
            >
              ⬇️ Auto-scroll: {autoScroll ? 'ON' : 'OFF'}
            </button>
          </div>
        </div>

        {/* Phase 3: Active Session Speakers Strip */}
        <div className="speaker-registry-strip">
          <div className="speaker-registry-label">
            <span style={{ fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.05em', color: '#94a3b8' }}>
              Conversation Speakers ({speakerList.length})
            </span>
          </div>
          <div className="speaker-badges-scroll">
            {speakerList.map((spk) => {
              const style = getSpeakerStyle(spk.id);
              const isEditing = editingSpeakerId === spk.id;

              return (
                <div
                  key={spk.id}
                  className="speaker-badge-card"
                  style={{
                    backgroundColor: style.bg,
                    borderColor: style.border,
                  }}
                >
                  <div className="speaker-badge-header">
                    <span className="speaker-badge-icon" style={{ color: style.text }}>
                      {spk.is_local_user ? '🎙️' : '👤'}
                    </span>
                    {isEditing ? (
                      <div className="speaker-rename-inline">
                        <input
                          type="text"
                          className="rename-input"
                          value={editNameValue}
                          onChange={(e) => setEditNameValue(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') handleSaveRename(spk.id);
                            if (e.key === 'Escape') handleCancelRename();
                          }}
                          autoFocus
                          disabled={savingSpeaker}
                        />
                        <button
                          className="btn-rename-save"
                          onClick={() => handleSaveRename(spk.id)}
                          disabled={savingSpeaker}
                          title="Save display name"
                        >
                          ✓
                        </button>
                        <button
                          className="btn-rename-cancel"
                          onClick={handleCancelRename}
                          disabled={savingSpeaker}
                          title="Cancel"
                        >
                          ✕
                        </button>
                      </div>
                    ) : (
                      <div className="speaker-name-display-group">
                        <span className="speaker-display-name" style={{ color: style.text }}>
                          {spk.display_name}
                        </span>
                        <button
                          className="btn-inline-rename-trigger"
                          onClick={() => handleStartRename(spk.id, spk.display_name)}
                          title={`Rename ${spk.display_name}`}
                        >
                          ✎
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="speaker-badge-stats">
                    <span className="speaker-stat-pill">
                      {spk.is_local_user ? 'Mic (You)' : 'System Audio'}
                    </span>
                    <span className="speaker-stat-pill">
                      {spk.segment_count} turn{spk.segment_count !== 1 ? 's' : ''}
                    </span>
                    <span className="speaker-stat-pill">
                      {spk.total_duration ? `${Math.round(spk.total_duration)}s` : '0s'}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Real-time Telemetry Stats */}
        <div className="metrics-strip">
          <div className="metric-pill">
            <span className="metric-label">Segments:</span>
            <span className="metric-value">{totalSegments}</span>
          </div>
          <div className="metric-pill">
            <span className="metric-label">Speakers:</span>
            <span className="metric-value">{speakerList.length}</span>
          </div>
          {avgLatency !== null && (
            <div className="metric-pill">
              <span className="metric-label">Avg Latency:</span>
              <span className="metric-value">{avgLatency} ms</span>
            </div>
          )}
          <div className="metric-pill">
            <span className="metric-label">Mic Pipeline:</span>
            <span className={`status-tag status-${status.microphone.state}`}>
              {status.microphone.state}
            </span>
          </div>
          <div className="metric-pill">
            <span className="metric-label">Sys Pipeline:</span>
            <span className={`status-tag status-${status.system_audio.state}`}>
              {status.system_audio.state}
            </span>
          </div>
        </div>

        {/* Live Conversation Stream Area */}
        <div className="transcript-stream-box" ref={streamRef}>
          {transcripts.length === 0 ? (
            <div className="transcript-empty-state">
              <div className="empty-icon">🎧</div>
              <h4>No conversation speech recorded yet</h4>
              <p>
                Start listening in the call room. Spoken words will appear here as each speaker finishes a phrase.
              </p>
            </div>
          ) : (
            <div className="transcript-list">
              {transcripts.map((seg) => {
                const isMic = seg.source === 'microphone';
                const spkId = seg.speaker_id || (isMic ? 'user' : 'unknown');
                const speakerInfo = speakers[spkId];
                const displayName = speakerInfo?.display_name || seg.speaker_display_name || (isMic ? 'You' : 'Participant');
                const spkStyle = getSpeakerStyle(spkId);
                const isEditing = editingSpeakerId === spkId;

                const timeString = new Date(seg.created_at * 1000).toLocaleTimeString([], {
                  hour: '2-digit',
                  minute: '2-digit',
                  second: '2-digit',
                });

                return (
                  <div
                    key={seg.id}
                    className={`transcript-bubble-wrapper ${
                      isMic ? 'source-user' : 'source-system'
                    }`}
                  >
                    <div className="bubble-header">
                      <div className="speaker-identity">
                        <span
                          className="speaker-avatar-circle"
                          style={{
                            backgroundColor: spkStyle.bg,
                            borderColor: spkStyle.border,
                            color: spkStyle.text,
                          }}
                        >
                          {isMic ? '🎙️' : '👤'}
                        </span>

                        {isEditing ? (
                          <div className="bubble-rename-inline">
                            <input
                              type="text"
                              className="rename-input-sm"
                              value={editNameValue}
                              onChange={(e) => setEditNameValue(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') handleSaveRename(spkId);
                                if (e.key === 'Escape') handleCancelRename();
                              }}
                              autoFocus
                              disabled={savingSpeaker}
                            />
                            <button
                              className="btn-rename-save-sm"
                              onClick={() => handleSaveRename(spkId)}
                              disabled={savingSpeaker}
                            >
                              ✓
                            </button>
                            <button
                              className="btn-rename-cancel-sm"
                              onClick={handleCancelRename}
                              disabled={savingSpeaker}
                            >
                              ✕
                            </button>
                          </div>
                        ) : (
                          <div className="speaker-display-box">
                            <span
                              className="speaker-pill"
                              style={{
                                backgroundColor: spkStyle.bg,
                                borderColor: spkStyle.border,
                                color: spkStyle.text,
                              }}
                            >
                              {displayName}
                            </span>
                            <button
                              className="btn-bubble-rename-trigger"
                              onClick={() => handleStartRename(spkId, displayName)}
                              title={`Rename ${displayName}`}
                            >
                              ✎
                            </button>
                          </div>
                        )}

                        <span className="source-stream-tag">
                          {isMic ? 'Microphone' : 'System Loopback'}
                        </span>
                      </div>

                      <div className="bubble-meta">
                        {seg.speaker_confidence !== null && seg.speaker_confidence !== undefined && (
                          <span
                            className="meta-spk-conf"
                            title={`Speaker attribution confidence: ${Math.round(seg.speaker_confidence * 100)}%`}
                          >
                            🎯 {Math.round(seg.speaker_confidence * 100)}%
                          </span>
                        )}
                        {seg.language && <span className="meta-lang">{seg.language.toUpperCase()}</span>}
                        {seg.confidence !== null && seg.confidence !== undefined && (
                          <span className="meta-conf">{Math.round(seg.confidence * 100)}%</span>
                        )}
                        <span className="meta-time">{timeString}</span>
                      </div>
                    </div>

                    <div className="bubble-body">
                      {seg.text}

                      {/* Word timestamp explorer if available */}
                      {seg.words && seg.words.length > 0 && (
                        <div className="word-token-expander">
                          <button
                            className="btn-word-toggle"
                            onClick={() =>
                              setShowWordsForSegment(
                                showWordsForSegment === seg.id ? null : seg.id
                              )
                            }
                          >
                            {showWordsForSegment === seg.id ? 'Hide Word Timestamps ▲' : 'Word Timestamps ▼'}
                          </button>
                          {showWordsForSegment === seg.id && (
                            <div className="word-tokens-grid">
                              {seg.words.map((w, wIdx) => (
                                <span key={wIdx} className="word-token-chip" title={`Start: ${w.start}s, End: ${w.end}s, Prob: ${w.probability}`}>
                                  <span className="word-token-text">{w.word}</span>
                                  <span className="word-token-prob">{Math.round(w.probability * 100)}%</span>
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}

            </div>
          )}
        </div>
      </div>

      <div className="card-footer">
        <span>VAD: Silero ONNX (16 kHz)</span>
        <span>Diarization: CAM++ VoxCeleb Embedding</span>
        <span>ASR: {status.model_size === 'parakeet' ? 'NVIDIA Parakeet' : 'CTranslate2 faster-whisper'}</span>
      </div>
    </div>
  );
}

function roundFloat(val: number): number {
  return Math.round(val * 100) / 100;
}

import { localFetch } from '../services/localConnection';
import { useState, useEffect, useRef, useCallback } from 'react';
import {
  Speaker,
  TranscriptSegment,
  TranscriptionMetricsPayload,
  TranscriptionStatusResponse,
  WebSocketMessage,
} from '../types';
import {
  CheckIcon,
  EditIcon,
  SearchIcon,
  StarIcon,
  TrashIcon,
  UsersIcon,
  XIcon,
} from './Icons';

interface TranscriptPanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
  onNotify?: (message: string) => void;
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

export function TranscriptPanel({ httpUrl, subscribe, sendMessage, onNotify }: TranscriptPanelProps) {
  const [transcripts, setTranscripts] = useState<TranscriptSegment[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterMode, setFilterMode] = useState<'all' | 'you' | 'questions' | 'starred'>('all');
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
  const [uploadingAudio, setUploadingAudio] = useState<boolean>(false);

  const streamRef = useRef<HTMLDivElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleUploadAudio = async (file: File) => {
    setUploadingAudio(true);
    setErrorMsg(null);
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('Could not read audio file.'));
        reader.readAsDataURL(file);
      });
      const res = await localFetch(`${httpUrl}/ai/transcribe-file`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          filename: file.name,
          content_base64: dataUrl,
          language: 'en',
          speaker_name: file.name.replace(/\.[^.]+$/, '').slice(0, 32) || 'Recording',
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Audio transcription failed.');
      onNotify?.(`Transcribed ${data.segments_ingested} segments via ${data.model}`);
      void fetchSegments();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploadingAudio(false);
    }
  };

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

  // Hydrate existing session transcript segments on mount/reconnect
  const fetchSegments = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/intelligence/segments`);
      if (res.ok) {
        const list: TranscriptSegment[] = await res.json();
        setTranscripts(list);
      }
    } catch {
      // Ignore hydration errors during initial offline load
    }
  }, [httpUrl]);

  const handleToggleBookmark = async (segmentId: string) => {
    try {
      const res = await localFetch(`${httpUrl}/intelligence/segments/${segmentId}/bookmark`, {
        method: 'POST',
      });
      if (res.ok) {
        const updated: TranscriptSegment = await res.json();
        setTranscripts((prev) => prev.map((s) => (s.id === segmentId ? updated : s)));
        onNotify?.(updated.bookmarked ? 'Moment bookmarked' : 'Bookmark removed');
      }
    } catch {
      onNotify?.('Could not update bookmark');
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
      } else if (msg.type === 'segment_updated' && msg.payload) {
        const updated = msg.payload as TranscriptSegment;
        setTranscripts((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      } else if (msg.type === 'session_cleared') {
        setTranscripts([]);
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
    fetchSegments();
  }, [fetchStatus, fetchMetrics, fetchSpeakers, fetchSegments]);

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

  const speakerStats = new Map<string, { count: number; duration: number }>();
  for (const seg of transcripts) {
    const sid = seg.speaker_id || (seg.source === 'microphone' ? 'user' : 'unknown');
    const current = speakerStats.get(sid) || { count: 0, duration: 0 };
    current.count += 1;
    current.duration += seg.duration || 0;
    speakerStats.set(sid, current);
  }
  const speakerList = Object.values(speakers).map((spk) => {
    const live = speakerStats.get(spk.id);
    if (transcripts.length > 0 && live) {
      return { ...spk, segment_count: live.count, total_duration: roundFloat(live.duration) };
    }
    if (transcripts.length > 0 && !live) {
      return { ...spk, segment_count: 0, total_duration: 0 };
    }
    return spk;
  });
  const totalDuration = speakerList.reduce((acc, s) => acc + (s.total_duration || 0), 0);

  const normalizedQuery = searchQuery.trim().toLowerCase();
  const visibleTranscripts = transcripts.filter((seg) => {
    if (filterMode === 'you' && seg.source !== 'microphone' && seg.speaker_id !== 'user') return false;
    if (filterMode === 'questions' && !seg.text.includes('?')) return false;
    if (filterMode === 'starred' && !seg.bookmarked) return false;
    if (normalizedQuery) {
      const spkName = (speakers[seg.speaker_id || '']?.display_name || seg.speaker_display_name || '').toLowerCase();
      return seg.text.toLowerCase().includes(normalizedQuery) || spkName.includes(normalizedQuery);
    }
    return true;
  });

  return (
    <div className={`card transcript-card ${status.active ? 'transcript-card-active' : ''}`}>
      {/* Header */}
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><UsersIcon size={17} /></span>
          <div>
            <h3>Conversation transcript</h3>
            <span className="card-subtitle">
              Search, bookmark key moments, and rename callers for clearer alerts.
            </span>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          {status.active ? (
            <span className="recording-indicator">
              <span className="recording-dot"></span>
              Live
            </span>
          ) : (
            <span className="phase-pill">Standby</span>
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
          <p className="control-inline helper-copy">
            On-device transcript · {status.active ? 'Listening live' : 'Start listening in Call room or run a demo call'}
          </p>

          {/* Action buttons */}
          <div className="action-row">
            <input
              ref={fileInputRef}
              id="upload-audio-file"
              name="upload-audio-file"
              type="file"
              accept="audio/*,.mp3,.wav,.m4a,.webm,.ogg"
              style={{ display: 'none' }}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = '';
                if (file) void handleUploadAudio(file);
              }}
            />
            <button
              type="button"
              className="btn-icon-labeled"
              disabled={uploadingAudio}
              onClick={() => fileInputRef.current?.click()}
              title="Transcribe a recorded audio file using Groq Whisper API (enable in Settings)"
            >
              {uploadingAudio ? 'Transcribing...' : 'Analyze recording'}
            </button>
            {status.active && (
              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={handleStop}
                disabled={loading}
              >
                <span>{loading ? 'Stopping...' : 'Stop listening'}</span>
              </button>
            )}

            <button
              type="button"
              className="btn-icon-labeled"
              onClick={handleClear}
              disabled={transcripts.length === 0}
              title="Clear visible transcript list"
            >
              <TrashIcon size={14} /> Clear view
            </button>

            <button
              type="button"
              className={`btn-icon-labeled ${autoScroll ? 'btn-active' : ''}`}
              onClick={() => setAutoScroll(!autoScroll)}
              title="Toggle automatic scrolling"
            >
              Auto-scroll: {autoScroll ? 'On' : 'Off'}
            </button>
          </div>
        </div>

        {/* Search & Filters */}
        <div className="transcript-filter-bar">
          <div className="search-input-wrap">
            <SearchIcon size={15} />
            <input
              id="transcript-search"
              name="transcript-search"
              type="search"
              aria-label="Search transcript"
              placeholder="Search words or speaker names..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
          <div className="filter-chip-group" role="group" aria-label="Filter transcript">
            {(['all', 'you', 'questions', 'starred'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                className={`filter-pill ${filterMode === mode ? 'active' : ''}`}
                onClick={() => setFilterMode(mode)}
              >
                {mode === 'all' ? 'All' : mode === 'you' ? 'You' : mode === 'questions' ? 'Questions' : 'Starred'}
              </button>
            ))}
          </div>
        </div>

        {/* Phase 3: Active Session Speakers Strip */}
        <div className="speaker-registry-strip">
          <div className="speaker-registry-label">
            <span className="eyebrow">Speakers ({speakerList.length})</span>
          </div>
          <div className="speaker-badges-scroll">
            {speakerList.map((spk) => {
              const isEditing = editingSpeakerId === spk.id;
              const share = totalDuration > 0 ? Math.round(((spk.total_duration || 0) / totalDuration) * 100) : 0;

              return (
                <div
                  key={spk.id}
                  className="speaker-badge-card"
                  style={{
                    backgroundColor: '#151c17',
                    borderColor: '#2d3a30',
                  }}
                >
                  <div className="speaker-badge-header">
                    {isEditing ? (
                      <div className="speaker-rename-inline">
                        <input
                          id={`rename-speaker-${spk.id}`}
                          name={`rename-speaker-${spk.id}`}
                          aria-label={`New name for ${spk.display_name}`}
                          type="text"
                          className="rename-input"
                          value={editNameValue}
                          onChange={(e) => setEditNameValue(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') void handleSaveRename(spk.id);
                            if (e.key === 'Escape') handleCancelRename();
                          }}
                          autoFocus
                          disabled={savingSpeaker}
                        />
                        <button
                          type="button"
                          className="btn-rename-save"
                          onClick={() => void handleSaveRename(spk.id)}
                          disabled={savingSpeaker}
                          aria-label="Save display name"
                          title="Save display name"
                        >
                          <CheckIcon size={13} />
                        </button>
                        <button
                          type="button"
                          className="btn-rename-cancel"
                          onClick={handleCancelRename}
                          disabled={savingSpeaker}
                          aria-label="Cancel rename"
                          title="Cancel"
                        >
                          <XIcon size={13} />
                        </button>
                      </div>
                    ) : (
                      <div className="speaker-name-display-group">
                        <span className="speaker-display-name" style={{ color: spk.is_local_user ? '#c6f582' : '#f2f5ef' }}>
                          {spk.display_name}
                        </span>
                        <button
                          type="button"
                          className="btn-inline-rename-trigger"
                          onClick={() => handleStartRename(spk.id, spk.display_name)}
                          aria-label={`Rename ${spk.display_name}`}
                          title={`Rename ${spk.display_name}`}
                        >
                          <EditIcon size={11} /> Rename
                        </button>
                      </div>
                    )}
                  </div>
                  <div className="speaker-badge-stats">
                    <span className="speaker-stat-pill">
                      {spk.is_local_user ? 'Your mic' : 'Caller'}
                    </span>
                    <span className="speaker-stat-pill">
                      {spk.segment_count} turn{spk.segment_count !== 1 ? 's' : ''}
                    </span>
                    <span className="speaker-stat-pill">
                      {spk.total_duration ? `${Math.round(spk.total_duration)}s (${share}%)` : '0s'}
                    </span>
                  </div>
                  {totalDuration > 0 && (
                    <div className="talk-share-bar" aria-hidden="true">
                      <div className="talk-share-fill" style={{ width: `${share}%`, background: spk.is_local_user ? '#c6f582' : '#4ade80' }} />
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Real-time Telemetry Stats */}
        <div className="metrics-strip">
          <div className="metric-pill">
            <span className="metric-label">Utterances:</span>
            <span className="metric-value">{totalSegments}</span>
          </div>
          <div className="metric-pill">
            <span className="metric-label">Showing:</span>
            <span className="metric-value">{visibleTranscripts.length}</span>
          </div>
          {avgLatency !== null && (
            <div className="metric-pill">
              <span className="metric-label">Avg latency:</span>
              <span className="metric-value">{avgLatency} ms</span>
            </div>
          )}
          <div className="metric-pill">
            <span className="metric-label">Microphone:</span>
            <span className={`status-tag status-${status.microphone.state}`}>
              {status.microphone.state}
            </span>
          </div>
          <div className="metric-pill">
            <span className="metric-label">Call audio:</span>
            <span className={`status-tag status-${status.system_audio.state}`}>
              {status.system_audio.state}
            </span>
          </div>
        </div>

        {/* Live Conversation Stream Area */}
        <div className="transcript-stream-box" ref={streamRef}>
          {visibleTranscripts.length === 0 ? (
            <div className="transcript-empty-state">
              <h4>{transcripts.length === 0 ? 'No speech captured yet' : 'No matching lines'}</h4>
              <p>
                {transcripts.length === 0
                  ? 'Start listening in Call room—or click Try demo call to test with realistic dialogue.'
                  : 'Clear your search or switch filter chips to see all utterances.'}
              </p>
            </div>
          ) : (
            <div className="transcript-list">
              {visibleTranscripts.map((seg) => {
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
                    className={`transcript-bubble-wrapper ${isMic ? 'source-user' : 'source-system'} ${seg.bookmarked ? 'is-bookmarked' : ''}`}
                  >
                    <div className="bubble-header">
                      <div className="speaker-identity">
                        {isEditing ? (
                          <div className="bubble-rename-inline">
                            <input
                              id={`bubble-rename-${seg.id}`}
                              name={`bubble-rename-${seg.id}`}
                              aria-label={`New name for ${displayName}`}
                              type="text"
                              className="rename-input-sm"
                              value={editNameValue}
                              onChange={(e) => setEditNameValue(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') void handleSaveRename(spkId);
                                if (e.key === 'Escape') handleCancelRename();
                              }}
                              autoFocus
                              disabled={savingSpeaker}
                            />
                            <button
                              type="button"
                              className="btn-rename-save-sm"
                              onClick={() => void handleSaveRename(spkId)}
                              disabled={savingSpeaker}
                              aria-label="Save speaker name"
                            >
                              <CheckIcon size={12} />
                            </button>
                            <button
                              type="button"
                              className="btn-rename-cancel-sm"
                              onClick={handleCancelRename}
                              disabled={savingSpeaker}
                              aria-label="Cancel rename"
                            >
                              <XIcon size={12} />
                            </button>
                          </div>
                        ) : (
                          <div className="speaker-display-box">
                            <span
                              className="speaker-pill"
                              style={{
                                backgroundColor: isMic ? 'rgba(198,245,130,0.14)' : spkStyle.bg,
                                borderColor: isMic ? 'rgba(198,245,130,0.4)' : spkStyle.border,
                                color: isMic ? '#d8f9a6' : spkStyle.text,
                              }}
                            >
                              {displayName}
                            </span>
                            <button
                              type="button"
                              className="btn-bubble-rename-trigger"
                              onClick={() => handleStartRename(spkId, displayName)}
                              aria-label={`Rename ${displayName}`}
                              title={`Rename ${displayName}`}
                            >
                              <EditIcon size={11} />
                            </button>
                          </div>
                        )}

                        <span className="source-stream-tag">
                          {isMic ? 'Your mic' : 'Call audio'}
                        </span>
                      </div>

                      <div className="bubble-meta">
                        <button
                          type="button"
                          className={`bookmark-btn ${seg.bookmarked ? 'active' : ''}`}
                          onClick={() => void handleToggleBookmark(seg.id)}
                          aria-pressed={!!seg.bookmarked}
                          aria-label={seg.bookmarked ? 'Remove bookmark' : 'Bookmark utterance'}
                        >
                          <StarIcon size={12} filled={!!seg.bookmarked} />
                          {seg.bookmarked ? 'Starred' : 'Star'}
                        </button>
                        {seg.speaker_confidence !== null && seg.speaker_confidence !== undefined && (
                          <span
                            className="meta-spk-conf"
                            title={`Speaker confidence: ${Math.round(seg.speaker_confidence * 100)}%`}
                          >
                            {Math.round(seg.speaker_confidence * 100)}%
                          </span>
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
        <span>On-device speech processing</span>
        <span>Press star on any line to pin it to your recap</span>
      </div>
    </div>
  );
}

function roundFloat(val: number): number {
  return Math.round(val * 100) / 100;
}

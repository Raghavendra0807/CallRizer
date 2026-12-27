import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import {
  AttentionEvent,
  AttentionPreferences,
  AttentionStatusResponse,
  AttentionSummary,
  PriorityLevel,
  WebSocketMessage,
} from '../types';

interface AttentionPanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
  highlightEventId?: string | null;
}

export function AttentionPanel({ httpUrl, subscribe, highlightEventId }: AttentionPanelProps) {
  const [activeTab, setActiveTab] = useState<'alerts' | 'history' | 'summary' | 'preferences'>('alerts');
  const [events, setEvents] = useState<AttentionEvent[]>([]);
  const [summary, setSummary] = useState<AttentionSummary | null>(null);
  const [priorityFilter, setPriorityFilter] = useState<PriorityLevel | 'all'>('all');
  const [preferences, setPreferences] = useState<AttentionPreferences>({
    alert_on_direct_questions: true,
    alert_on_assigned_tasks: true,
    alert_on_deadline_changes: true,
    alert_on_unanswered_questions: true,
    alert_on_commitments: true,
    allow_medium_priority_alerts: false,
    cooldown_seconds: 30,
    enable_digest_mode: false,
    enable_native_notifications: true,
    quiet_mode: false,
    quiet_mode_override_critical: true,
    notification_sound: true,
    reply_window_seconds: 3,
    suppress_on_local_speech: false,
    show_popup_details: true,
    critical_threshold: 85.0,
    high_threshold: 65.0,
    medium_threshold: 35.0,
  });
  const [status, setStatus] = useState<AttentionStatusResponse>({
    active: true,
    total_events: 0,
    critical_events: 0,
    high_events: 0,
    medium_events: 0,
    low_events: 0,
    pending_notifications: 0,
    acknowledged_events: 0,
    preferences: {
      alert_on_direct_questions: true,
      alert_on_assigned_tasks: true,
      alert_on_deadline_changes: true,
      alert_on_unanswered_questions: true,
      alert_on_commitments: true,
      allow_medium_priority_alerts: false,
      cooldown_seconds: 30,
      enable_digest_mode: false,
      enable_native_notifications: true,
      quiet_mode: false,
      quiet_mode_override_critical: true,
      notification_sound: true,
      reply_window_seconds: 3,
      suppress_on_local_speech: false,
      show_popup_details: true,
      critical_threshold: 85.0,
      high_threshold: 65.0,
      medium_threshold: 35.0,
    },
  });

  const [savingPrefs, setSavingPrefs] = useState(false);
  const [prefsSuccess, setPrefsSuccess] = useState(false);

  // Fetch initial attention data
  const fetchAttentionData = useCallback(async () => {
    try {
      const [eventsRes, statusRes, summaryRes, prefsRes] = await Promise.all([
        localFetch(`${httpUrl}/attention/events?limit=50`),
        localFetch(`${httpUrl}/attention/status`),
        localFetch(`${httpUrl}/attention/summary`),
        localFetch(`${httpUrl}/attention/preferences`),
      ]);

      if (eventsRes.ok) {
        const evList = await eventsRes.json();
        setEvents(evList);
      }
      if (statusRes.ok) {
        const st = await statusRes.json();
        setStatus(st);
      }
      if (summaryRes.ok) {
        const sum = await summaryRes.json();
        setSummary(sum);
      }
      if (prefsRes.ok) {
        const pr = await prefsRes.json();
        setPreferences(pr);
      }
    } catch (err) {
      console.warn('Could not fetch attention data:', err);
    }
  }, [httpUrl]);

  // Acknowledge alert
  const handleAcknowledge = async (eventId: string) => {
    try {
      const res = await localFetch(`${httpUrl}/attention/events/${eventId}/acknowledge`, {
        method: 'POST',
      });
      if (res.ok) {
        const updated: AttentionEvent = await res.json();
        setEvents((prev) =>
          prev.map((e) => (e.attention_event_id === eventId ? updated : e))
        );
      }
    } catch (err) {
      console.error('Failed to acknowledge event:', err);
    }
  };

  // Dismiss alert
  const handleDismiss = async (eventId: string) => {
    try {
      const res = await localFetch(`${httpUrl}/attention/events/${eventId}/dismiss`, {
        method: 'POST',
      });
      if (res.ok) {
        const updated: AttentionEvent = await res.json();
        setEvents((prev) =>
          prev.map((e) => (e.attention_event_id === eventId ? updated : e))
        );
      }
    } catch (err) {
      console.error('Failed to dismiss event:', err);
    }
  };

  // Save Preferences
  const handleSavePreferences = async (newPrefs: AttentionPreferences) => {
    setSavingPrefs(true);
    setPrefsSuccess(false);
    try {
      const res = await localFetch(`${httpUrl}/attention/preferences`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(newPrefs),
      });
      if (res.ok) {
        const updated = await res.json();
        setPreferences(updated);
        setPrefsSuccess(true);
        setTimeout(() => setPrefsSuccess(false), 2500);
      }
    } catch (err) {
      console.error('Failed to update attention preferences:', err);
    } finally {
      setSavingPrefs(false);
    }
  };

  // Subscribe to real-time WebSocket events
  useEffect(() => {
    fetchAttentionData();

    if (highlightEventId) {
      setActiveTab('alerts');
    }

    const unsubscribe = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'attention_event' || msg.type === 'attention_event_updated') {
        const newEv: AttentionEvent = msg.payload as any;
        setEvents((prev) => [newEv, ...prev.filter((e) => e.attention_event_id !== newEv.attention_event_id)]);
      } else if (
        msg.type === 'attention_event_acknowledged' ||
        msg.type === 'attention_event_delivered' ||
        msg.type === 'attention_event_failed'
      ) {
        const updatedEv: AttentionEvent = msg.payload as any;
        setEvents((prev) =>
          prev.map((e) => (e.attention_event_id === updatedEv.attention_event_id ? updatedEv : e))
        );
      } else if (msg.type === 'attention_status') {
        setStatus(msg.payload as any);
        if (msg.payload?.total_events === 0) setEvents([]);
      } else if (msg.type === 'attention_preferences_updated') {
        setPreferences(msg.payload as any);
      }
    });

    return () => unsubscribe();
  }, [fetchAttentionData, subscribe, highlightEventId]);

  // Filtered active alerts (requires attention and not dismissed/acknowledged)
  const activeAlerts = events.filter(
    (e) => e.requires_attention && !e.acknowledged && e.notification_status !== 'dismissed'
  );

  // Filtered history list
  const filteredEvents = events.filter((e) => {
    if (priorityFilter === 'all') return true;
    return e.priority === priorityFilter;
  });

  const getPriorityBadgeClass = (priority: PriorityLevel) => {
    switch (priority) {
      case 'critical':
        return 'priority-badge-critical';
      case 'high':
        return 'priority-badge-high';
      case 'medium':
        return 'priority-badge-medium';
      case 'low':
      default:
        return 'priority-badge-low';
    }
  };

  return (
    <div className="card attention-panel">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon">◉</span>
          <div>
            <h3>Alert inbox</h3>
            <p className="panel-subtitle">Questions and requests that need your response.</p>
          </div>
        </div>
        <div className="panel-header-badges">
          {activeAlerts.length > 0 && (
            <span className="alert-count-pill">{activeAlerts.length} Action Needed</span>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="panel-tabs">
        <button
          className={`tab-btn ${activeTab === 'alerts' ? 'active' : ''}`}
          onClick={() => setActiveTab('alerts')}
        >
          Pending ({activeAlerts.length})
        </button>
        <button
          className={`tab-btn ${activeTab === 'summary' ? 'active' : ''}`}
          onClick={() => {
            setActiveTab('summary');
            fetchAttentionData();
          }}
        >
          Summary
        </button>
        <button
          className={`tab-btn ${activeTab === 'history' ? 'active' : ''}`}
          onClick={() => setActiveTab('history')}
        >
          History ({events.length})
        </button>
        <button
          className={`tab-btn ${activeTab === 'preferences' ? 'active' : ''}`}
          onClick={() => setActiveTab('preferences')}
        >
          Preferences
        </button>
      </div>

      <div className="panel-content">
        {/* TAB 1: ACTIVE ALERTS */}
        {activeTab === 'alerts' && (
          <div className="attention-list">
            {activeAlerts.length === 0 ? (
              <div className="empty-panel-state">

                <h4>You’re all caught up</h4>
                <p>Questions directed to you will appear here during a call.</p>
              </div>
            ) : (
              activeAlerts.map((ev) => (
                <div key={ev.attention_event_id} id={`alert-${ev.attention_event_id}`} className={`attention-alert-card border-${ev.priority}${highlightEventId === ev.attention_event_id ? " selected-alert" : ""}`}>
                  <div className="alert-card-header">
                    <span className={`priority-badge ${getPriorityBadgeClass(ev.priority)}`}>
                      {ev.priority.toUpperCase()} ({Math.round(ev.score)})
                    </span>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                      {ev.delivered_at && (
                        <span className="delivery-status-badge badge-delivered">✓ Delivered</span>
                      )}
                      {ev.delivery_error && (
                        <span className="delivery-status-badge badge-failed" title={ev.delivery_error}>
                          ⚠ Failed
                        </span>
                      )}
                      {preferences.quiet_mode && (
                        <span className="delivery-status-badge badge-quiet">🔕 Muted</span>
                      )}
                      <span className="alert-recommendation-tag">
                        Action: {ev.notification_recommendation}
                      </span>
                    </div>
                  </div>

                  <h4 className="alert-title">{ev.speaker_name || 'Meeting speaker'}</h4>
                  <p className="alert-description">{ev.spoken_text || ev.description}</p>
                  <div className="alert-action-bar">
                    <button
                      className="btn-primary-sm"
                      onClick={() => handleAcknowledge(ev.attention_event_id)}
                    >
                      ✓ Acknowledge
                    </button>
                    <button
                      className="btn-secondary-sm"
                      onClick={() => handleDismiss(ev.attention_event_id)}
                    >
                      Dismiss
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {/* TAB 2: CONTEXTUAL SUMMARY */}
        {activeTab === 'summary' && (
          <div className="attention-summary-view">
            <div className="summary-metrics-grid">
              <div className="metric-box">
                <span className="metric-number">{summary?.direct_questions_count ?? 0}</span>
                <span className="metric-label">Questions Awaiting You</span>
              </div>
              <div className="metric-box">
                <span className="metric-number">{summary?.assigned_tasks_count ?? 0}</span>
                <span className="metric-label">Tasks Assigned to You</span>
              </div>
              <div className="metric-box">
                <span className="metric-number">{summary?.upcoming_deadlines.length ?? 0}</span>
                <span className="metric-label">Active Deadlines</span>
              </div>
            </div>

            {/* Upcoming Deadlines */}
            <div className="summary-section">
              <h4 className="summary-section-title">⏱️ Upcoming Deadlines</h4>
              {summary && summary.upcoming_deadlines.length > 0 ? (
                <ul className="summary-deadline-list">
                  {summary.upcoming_deadlines.map((dl, idx) => (
                    <li key={idx} className="deadline-item">
                      <span className="deadline-dot">●</span>
                      <span>{dl}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted-italic">No upcoming deadlines detected in active discussion.</p>
              )}
            </div>

            {/* Key Developments */}
            <div className="summary-section">
              <h4 className="summary-section-title">📌 Key Developments</h4>
              {summary && summary.key_developments.length > 0 ? (
                <ul className="key-developments-list">
                  {summary.key_developments.map((dev, idx) => (
                    <li key={idx} className="development-item">
                      {dev}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-muted-italic">No critical developments recorded yet.</p>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: HISTORY */}
        {activeTab === 'history' && (
          <div className="attention-history-view">
            <div className="filter-pill-row">
              {(['all', 'critical', 'high', 'medium', 'low'] as const).map((lvl) => (
                <button
                  key={lvl}
                  className={`filter-pill ${priorityFilter === lvl ? 'active' : ''}`}
                  onClick={() => setPriorityFilter(lvl)}
                >
                  {lvl.toUpperCase()}
                </button>
              ))}
            </div>

            <div className="history-event-list">
              {filteredEvents.length === 0 ? (
                <p className="text-muted-italic" style={{ padding: '16px' }}>
                  No historical events matching filter.
                </p>
              ) : (
                filteredEvents.map((ev) => (
                  <div key={ev.attention_event_id} className="history-event-row">
                    <div className="history-left">
                      <span className={`priority-badge ${getPriorityBadgeClass(ev.priority)}`}>
                        {ev.priority.slice(0, 4).toUpperCase()}
                      </span>
                      <div>
                        <div className="history-title">{ev.title}</div>
                        <div className="history-desc">{ev.speaker_name} · {ev.spoken_text || ev.description}</div>
                        <div className="history-sub text-muted">
                          Score: {ev.score} &bull; Policy: {ev.notification_recommendation} &bull; Status: {ev.notification_status}
                        </div>
                      </div>
                    </div>
                    {ev.requires_attention && !ev.acknowledged && (
                      <button
                        className="btn-xs"
                        onClick={() => handleAcknowledge(ev.attention_event_id)}
                      >
                        Acknowledge
                      </button>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        )}

        {/* TAB 4: PREFERENCES */}
        {activeTab === 'preferences' && (
          <div className="preferences-form">
            <h4 style={{ marginBottom: '12px' }}>Desktop Notification &amp; Quiet Mode Controls</h4>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.enable_native_notifications}
                onChange={(e) =>
                  setPreferences({ ...preferences, enable_native_notifications: e.target.checked })
                }
              />
              <span><strong>Enable Native Windows Notifications</strong> (OS desktop toast popups)</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.quiet_mode}
                onChange={(e) =>
                  setPreferences({ ...preferences, quiet_mode: e.target.checked })
                }
              />
              <span><strong>Quiet Mode (Do Not Disturb)</strong> — Mute desktop alerts while preserving session history</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.quiet_mode_override_critical}
                onChange={(e) =>
                  setPreferences({ ...preferences, quiet_mode_override_critical: e.target.checked })
                }
              />
              <span>Allow <strong>CRITICAL</strong> alerts to break through Quiet Mode</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.notification_sound}
                onChange={(e) =>
                  setPreferences({ ...preferences, notification_sound: e.target.checked })
                }
              />
              <span>Play audio chime on desktop notifications</span>
            </label>

            <h4 style={{ margin: '14px 0 10px 0' }}>Conversational Alert Categories</h4>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.alert_on_direct_questions}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_direct_questions: e.target.checked })
                }
              />
              <span>Alert when directly addressed with a question</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.alert_on_assigned_tasks}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_assigned_tasks: e.target.checked })
                }
              />
              <span>Alert when an actionable task is assigned to you</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.alert_on_deadline_changes}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_deadline_changes: e.target.checked })
                }
              />
              <span>Alert on task deadline changes or tightened schedules</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.allow_medium_priority_alerts}
                onChange={(e) =>
                  setPreferences({ ...preferences, allow_medium_priority_alerts: e.target.checked })
                }
              />
              <span>Allow Medium Priority alerts to notify immediately</span>
            </label>

            <label className="pref-toggle-label">
              <input
                type="checkbox"
                checked={preferences.enable_digest_mode}
                onChange={(e) =>
                  setPreferences({ ...preferences, enable_digest_mode: e.target.checked })
                }
              />
              <span>Enable Digest Mode (batch non-critical updates)</span>
            </label>

            <div className="pref-slider-group">
              <label>
                Cooldown Window: <strong>{preferences.cooldown_seconds} seconds</strong>
              </label>
              <input
                type="range"
                min="5"
                max="120"
                step="5"
                value={preferences.cooldown_seconds}
                onChange={(e) =>
                  setPreferences({ ...preferences, cooldown_seconds: parseInt(e.target.value) })
                }
              />
              <span className="slider-hint">Prevents repeated duplicate interruptions for the same event</span>
            </div>

            <div style={{ marginTop: '16px', display: 'flex', alignItems: 'center', gap: '12px' }}>
              <button
                className="btn-primary-sm"
                disabled={savingPrefs}
                onClick={() => handleSavePreferences(preferences)}
              >
                {savingPrefs ? 'Saving...' : 'Save Settings'}
              </button>
              {prefsSuccess && <span className="save-success-tag">✓ Preferences Saved</span>}
            </div>
          </div>
        )}
      </div>

      <div className="card-footer">
        <span>Session: {status.total_events} events evaluated</span>
        <span>{status.acknowledged_events} acknowledged</span>
      </div>
    </div>
  );
}


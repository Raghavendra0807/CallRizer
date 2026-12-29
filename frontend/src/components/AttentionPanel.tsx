import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import {
  AttentionEvent,
  AttentionPreferences,
  AttentionStatusResponse,
  AttentionSummary,
  PriorityLevel,
  SuggestReplyResponse,
  WebSocketMessage,
} from '../types';
import { BellIcon, CheckIcon, ClockIcon, CopyIcon, SparkIcon, XIcon } from './Icons';

interface AttentionPanelProps {
  httpUrl: string;
  subscribe: (listener: (msg: WebSocketMessage) => void) => () => void;
  sendMessage?: (msg: WebSocketMessage) => boolean;
  highlightEventId?: string | null;
  notificationLabel?: string;
  onNotify?: (message: string) => void;
}

function isEventActive(e: AttentionEvent): boolean {
  if (
    !e.requires_attention ||
    e.acknowledged ||
    e.notification_status === 'dismissed' ||
    e.notification_status === 'suppressed' ||
    e.notification_recommendation === 'suppress'
  ) {
    return false;
  }
  if (e.snoozed_until && e.snoozed_until > Date.now() / 1000) {
    return false;
  }
  return true;
}

export function AttentionPanel({
  httpUrl,
  subscribe,
  highlightEventId,
  notificationLabel = 'Enable desktop notifications',
  onNotify,
}: AttentionPanelProps) {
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
    alert_on_watchlist_keywords: true,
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
  const [replyDrafts, setReplyDrafts] = useState<Record<string, SuggestReplyResponse>>({});
  const [draftingId, setDraftingId] = useState<string | null>(null);

  const handleDraftReply = async (ev: AttentionEvent) => {
    setDraftingId(ev.attention_event_id);
    try {
      const res = await localFetch(`${httpUrl}/ai/suggest-reply`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          alert_text: ev.spoken_text || ev.description,
          speaker_name: ev.speaker_name || 'Caller',
          context_snippet: ev.context_snippet || null,
        }),
      });
      if (res.ok) {
        const data: SuggestReplyResponse = await res.json();
        setReplyDrafts((prev) => ({ ...prev, [ev.attention_event_id]: data }));
      }
    } catch {
      onNotify?.('Could not draft reply right now');
    } finally {
      setDraftingId(null);
    }
  };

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

  // Save only preference fields edited in this panel to avoid overwriting Settings fields
  const handleSavePreferences = async (newPrefs: AttentionPreferences) => {
    setSavingPrefs(true);
    setPrefsSuccess(false);
    const patchPayload: Partial<AttentionPreferences> = {
      enable_native_notifications: newPrefs.enable_native_notifications,
      quiet_mode: newPrefs.quiet_mode,
      quiet_mode_override_critical: newPrefs.quiet_mode_override_critical,
      notification_sound: newPrefs.notification_sound,
      alert_on_direct_questions: newPrefs.alert_on_direct_questions,
      alert_on_assigned_tasks: newPrefs.alert_on_assigned_tasks,
      alert_on_deadline_changes: newPrefs.alert_on_deadline_changes,
      alert_on_unanswered_questions: newPrefs.alert_on_unanswered_questions,
      alert_on_commitments: newPrefs.alert_on_commitments,
      alert_on_watchlist_keywords: newPrefs.alert_on_watchlist_keywords ?? true,
      allow_medium_priority_alerts: newPrefs.allow_medium_priority_alerts,
      enable_digest_mode: newPrefs.enable_digest_mode,
      cooldown_seconds: newPrefs.cooldown_seconds,
    };
    try {
      const res = await localFetch(`${httpUrl}/attention/preferences`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(patchPayload),
      });
      if (res.ok) {
        const updated = await res.json();
        setPreferences(updated);
        setPrefsSuccess(true);
        onNotify?.('Alert preferences saved');
        setTimeout(() => setPrefsSuccess(false), 2500);
      }
    } catch (err) {
      console.error('Failed to update attention preferences:', err);
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleSnooze = async (eventId: string) => {
    try {
      const res = await localFetch(`${httpUrl}/attention/events/${eventId}/snooze`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ minutes: 5 }),
      });
      if (res.ok) {
        const updated: AttentionEvent = await res.json();
        setEvents((prev) => prev.map((e) => (e.attention_event_id === eventId ? updated : e)));
        onNotify?.('Alert snoozed for 5 minutes');
      }
    } catch (err) {
      console.error('Failed to snooze event:', err);
    }
  };

  const handleFeedback = async (eventId: string, feedback: 'helpful' | 'false_positive') => {
    try {
      const res = await localFetch(`${httpUrl}/attention/events/${eventId}/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ feedback }),
      });
      if (res.ok) {
        const updated: AttentionEvent = await res.json();
        setEvents((prev) => prev.map((e) => (e.attention_event_id === eventId ? updated : e)));
        onNotify?.(
          feedback === 'false_positive'
            ? 'Dismissed as not for you (logged to false-alert rate)'
            : 'Marked helpful'
        );
      }
    } catch (err) {
      console.error('Failed to send feedback:', err);
    }
  };

  const handleAcknowledgeAll = async () => {
    try {
      const res = await localFetch(`${httpUrl}/attention/events/acknowledge-all`, {
        method: 'POST',
      });
      if (res.ok) {
        void fetchAttentionData();
        onNotify?.('All pending alerts acknowledged');
      }
    } catch (err) {
      console.error('Failed to acknowledge all:', err);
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

  // Filtered active alerts (requires attention, not dismissed/acknowledged/snoozed)
  const activeAlerts = events.filter(isEventActive);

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
          <span className="card-icon"><BellIcon size={17} /></span>
          <div>
            <h3>Alert inbox</h3>
            <p className="panel-subtitle">Questions, tasks, and keywords that need your attention.</p>
          </div>
        </div>
        <div className="panel-header-badges" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
          {activeAlerts.length > 0 && (
            <>
              <span className="alert-count-pill">{activeAlerts.length} action needed</span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleAcknowledgeAll()}>
                <CheckIcon size={13} /> Clear all
              </button>
            </>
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
                        <span className="delivery-status-badge badge-delivered">Delivered</span>
                      )}
                      {ev.delivery_error && (
                        <span
                          className="delivery-status-badge badge-quiet"
                          title={ev.delivery_error}
                        >
                          {ev.delivery_error.toLowerCase().includes('permission') ? 'In-app only' : 'Delivery unavailable'}
                        </span>
                      )}
                      {preferences.quiet_mode && (
                        <span className="delivery-status-badge badge-quiet">Muted</span>
                      )}
                      <span className="alert-recommendation-tag">
                        Action: {ev.notification_recommendation}
                      </span>
                    </div>
                  </div>

                  <h4 className="alert-title">{ev.matched_keyword ? ev.title : ev.speaker_name || 'Meeting speaker'}</h4>
                  <p className="alert-description">{ev.spoken_text || ev.description}</p>
                  {ev.context_snippet && (
                    <div className="alert-context-box">
                      <strong>Before this:</strong> {ev.context_snippet}
                    </div>
                  )}
                  {ev.score_breakdown && ev.score_breakdown.length > 0 && (
                    <div className="score-breakdown-chips" aria-label="Score breakdown">
                      {ev.score_breakdown.map((reason, idx) => (
                        <span key={idx} className="score-chip">{reason}</span>
                      ))}
                    </div>
                  )}
                  <div className="alert-action-bar" style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
                    <button
                      type="button"
                      className="btn-primary-sm"
                      onClick={() => void handleAcknowledge(ev.attention_event_id)}
                    >
                      <CheckIcon size={13} /> Got it
                    </button>
                    <button
                      type="button"
                      className="btn-secondary-sm"
                      disabled={draftingId === ev.attention_event_id}
                      onClick={() => void handleDraftReply(ev)}
                    >
                      <SparkIcon size={13} /> {draftingId === ev.attention_event_id ? 'Drafting...' : 'Draft reply'}
                    </button>
                    <button
                      type="button"
                      className="btn-secondary-sm"
                      onClick={() => void handleSnooze(ev.attention_event_id)}
                    >
                      <ClockIcon size={13} /> Snooze 5m
                    </button>
                    <button
                      type="button"
                      className="btn-secondary-sm"
                      onClick={() => void handleFeedback(ev.attention_event_id, 'false_positive')}
                    >
                      <XIcon size={13} /> Not for me
                    </button>
                    <button
                      type="button"
                      className="btn-secondary-sm"
                      onClick={() => void handleDismiss(ev.attention_event_id)}
                    >
                      Dismiss
                    </button>
                  </div>
                  {replyDrafts[ev.attention_event_id] && (
                    <div className="reply-coach-box">
                      <div className="helper-copy" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                        <span>
                          Suggested replies · {replyDrafts[ev.attention_event_id].engine === 'llm'
                            ? `${replyDrafts[ev.attention_event_id].model} (${Math.round(replyDrafts[ev.attention_event_id].latency_ms)} ms)`
                            : 'instant local coach'}
                        </span>
                        <button
                          type="button"
                          className="inline-link-btn"
                          onClick={() => setReplyDrafts((prev) => {
                            const next = { ...prev };
                            delete next[ev.attention_event_id];
                            return next;
                          })}
                        >
                          Hide
                        </button>
                      </div>
                      {replyDrafts[ev.attention_event_id].replies.map((opt, idx) => (
                        <div key={idx} className="reply-option">
                          <div>
                            <strong>{opt.label}</strong>
                            <p>&ldquo;{opt.text}&rdquo;</p>
                          </div>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => {
                              void navigator.clipboard.writeText(opt.text);
                              onNotify?.('Reply copied');
                            }}
                          >
                            <CopyIcon size={12} /> Copy
                          </button>
                        </div>
                      ))}
                      {replyDrafts[ev.attention_event_id].key_point && (
                        <span className="helper-copy">{replyDrafts[ev.attention_event_id].key_point}</span>
                      )}
                    </div>
                  )}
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
              <h4 className="summary-section-title">Upcoming deadlines</h4>
              {summary && summary.upcoming_deadlines.length > 0 ? (
                <ul className="summary-deadline-list">
                  {summary.upcoming_deadlines.map((dl, idx) => (
                    <li key={idx} className="deadline-item">
                      <span className="deadline-dot" aria-hidden="true">●</span>
                      <span>{dl}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="helper-copy">No upcoming deadlines detected in active discussion.</p>
              )}
            </div>

            {/* Key Developments */}
            <div className="summary-section">
              <h4 className="summary-section-title">Key developments</h4>
              {summary && summary.key_developments.length > 0 ? (
                <ul className="key-developments-list">
                  {summary.key_developments.map((dev, idx) => (
                    <li key={idx} className="development-item">
                      {dev}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="helper-copy">No critical developments recorded yet.</p>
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
                <div className="empty-panel-state">
                  <p>No historical events match this filter.</p>
                </div>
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
                        <div className="history-sub helper-copy">
                          Score: {ev.score} · Status: {ev.notification_status}
                          {ev.feedback ? ` · Feedback: ${ev.feedback.replace('_', ' ')}` : ''}
                        </div>
                      </div>
                    </div>
                    {ev.requires_attention && !ev.acknowledged && ev.notification_status !== 'dismissed' && (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => void handleAcknowledge(ev.attention_event_id)}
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
            <h4 style={{ marginBottom: '10px' }}>Desktop notifications &amp; quiet mode</h4>

            <label className="pref-toggle-label" htmlFor="pref-native-notifications">
              <input
                id="pref-native-notifications"
                name="pref-native-notifications"
                type="checkbox"
                checked={preferences.enable_native_notifications}
                onChange={(e) =>
                  setPreferences({ ...preferences, enable_native_notifications: e.target.checked })
                }
              />
              <span><strong>{notificationLabel}</strong> (OS desktop pop-ups)</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-quiet-mode">
              <input
                id="pref-quiet-mode"
                name="pref-quiet-mode"
                type="checkbox"
                checked={preferences.quiet_mode}
                onChange={(e) =>
                  setPreferences({ ...preferences, quiet_mode: e.target.checked })
                }
              />
              <span><strong>Quiet mode</strong> — Mute pop-ups while keeping session history</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-quiet-override">
              <input
                id="pref-quiet-override"
                name="pref-quiet-override"
                type="checkbox"
                checked={preferences.quiet_mode_override_critical}
                onChange={(e) =>
                  setPreferences({ ...preferences, quiet_mode_override_critical: e.target.checked })
                }
              />
              <span>Allow <strong>critical</strong> alerts to break through quiet mode</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-sound">
              <input
                id="pref-sound"
                name="pref-sound"
                type="checkbox"
                checked={preferences.notification_sound}
                onChange={(e) =>
                  setPreferences({ ...preferences, notification_sound: e.target.checked })
                }
              />
              <span>Play subtle audio chime on alerts</span>
            </label>

            <h4 style={{ margin: '16px 0 8px 0' }}>Alert triggers</h4>

            <label className="pref-toggle-label" htmlFor="pref-direct-q">
              <input
                id="pref-direct-q"
                name="pref-direct-q"
                type="checkbox"
                checked={preferences.alert_on_direct_questions}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_direct_questions: e.target.checked })
                }
              />
              <span>Direct questions and name callouts</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-assigned-tasks">
              <input
                id="pref-assigned-tasks"
                name="pref-assigned-tasks"
                type="checkbox"
                checked={preferences.alert_on_assigned_tasks}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_assigned_tasks: e.target.checked })
                }
              />
              <span>Tasks assigned to you</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-deadlines">
              <input
                id="pref-deadlines"
                name="pref-deadlines"
                type="checkbox"
                checked={preferences.alert_on_deadline_changes}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_deadline_changes: e.target.checked })
                }
              />
              <span>Deadline changes and tighter schedules</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-watchlist">
              <input
                id="pref-watchlist"
                name="pref-watchlist"
                type="checkbox"
                checked={preferences.alert_on_watchlist_keywords ?? true}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_watchlist_keywords: e.target.checked })
                }
              />
              <span>Custom watchlist keywords (configured in Settings)</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-unanswered">
              <input
                id="pref-unanswered"
                name="pref-unanswered"
                type="checkbox"
                checked={preferences.alert_on_unanswered_questions}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_unanswered_questions: e.target.checked })
                }
              />
              <span>Unanswered open questions</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-commitments">
              <input
                id="pref-commitments"
                name="pref-commitments"
                type="checkbox"
                checked={preferences.alert_on_commitments}
                onChange={(e) =>
                  setPreferences({ ...preferences, alert_on_commitments: e.target.checked })
                }
              />
              <span>Spoken commitments and acceptances</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-medium">
              <input
                id="pref-medium"
                name="pref-medium"
                type="checkbox"
                checked={preferences.allow_medium_priority_alerts}
                onChange={(e) =>
                  setPreferences({ ...preferences, allow_medium_priority_alerts: e.target.checked })
                }
              />
              <span>Allow medium-priority alerts to notify immediately</span>
            </label>

            <label className="pref-toggle-label" htmlFor="pref-digest">
              <input
                id="pref-digest"
                name="pref-digest"
                type="checkbox"
                checked={preferences.enable_digest_mode}
                onChange={(e) =>
                  setPreferences({ ...preferences, enable_digest_mode: e.target.checked })
                }
              />
              <span>Batch lower-priority updates in digest mode</span>
            </label>

            <div className="pref-slider-group" style={{ marginTop: '12px' }}>
              <label htmlFor="pref-cooldown">
                Cooldown window: <strong>{preferences.cooldown_seconds} seconds</strong>
              </label>
              <input
                id="pref-cooldown"
                name="pref-cooldown"
                type="range"
                min="5"
                max="120"
                step="5"
                value={preferences.cooldown_seconds}
                onChange={(e) =>
                  setPreferences({ ...preferences, cooldown_seconds: parseInt(e.target.value, 10) })
                }
              />
              <span className="helper-copy">Prevents duplicate alerts for the same topic within this window.</span>
            </div>

            <div style={{ marginTop: '16px', display: 'flex', alignItems: 'center', gap: '12px' }}>
              <button
                type="button"
                className="btn-primary-sm"
                disabled={savingPrefs}
                onClick={() => void handleSavePreferences(preferences)}
              >
                {savingPrefs ? 'Saving...' : 'Save preferences'}
              </button>
              {prefsSuccess && <span className="save-success-tag">Saved</span>}
            </div>
          </div>
        )}
      </div>

      <div className="card-footer">
        <span>Session: {Math.max(status.total_events, events.length)} events evaluated</span>
        <span>{events.filter((e) => e.acknowledged).length} acknowledged</span>
      </div>
    </div>
  );
}


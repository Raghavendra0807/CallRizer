import { localFetch } from './services/localConnection';
import { useState, useEffect, useRef, useCallback, useMemo } from 'react';
import './App.css';
import './workspace.css';
import { isTauri, invoke } from '@tauri-apps/api/core';
import { listen, UnlistenFn } from '@tauri-apps/api/event';
import { useWebSocket } from './hooks/useWebSocket';
import { useBackendSupervisor } from './hooks/useBackendSupervisor';
import { ConnectionBadge } from './components/ConnectionBadge';
import { HealthCard } from './components/HealthCard';
import { AudioCaptureCard } from './components/AudioCaptureCard';
import { TranscriptPanel } from './components/TranscriptPanel';
import { IntelligencePanel } from './components/IntelligencePanel';
import { InsightsPanel } from './components/InsightsPanel';
import { AttentionPanel } from './components/AttentionPanel';
import { CallSimulator } from './components/CallSimulator';
import { CatchMeUpDrawer } from './components/CatchMeUpDrawer';
import { AISettingsCard } from './components/AISettingsCard';
import { CommandPalette, CommandItem } from './components/CommandPalette';
import { FloatingHUD } from './components/FloatingHUD';
import { FirstRunSetup } from './components/FirstRunSetup';
import { MessageConsole } from './components/MessageConsole';
import {
  CommandIcon,
  CopyIcon,
  DownloadIcon,
  SparkIcon,
} from './components/Icons';
import { NotificationDispatcher, NavigationTarget } from './services/NotificationDispatcher';
import { buildMarkdownRecap, buildSlackRecap, downloadTextFile } from './services/recapExport';
import {
  AppPreferences,
  AttentionEvent,
  AttentionPreferences,
  SessionRecap,
  StreamState,
  SystemInfoResponse,
  SystemModelsResponse,
  TranscriptionState,
  WebSocketMessage,
} from './types';

type WorkspacePage = 'call' | 'transcript' | 'insights' | 'settings';

const PAGE_META: Record<WorkspacePage, { label: string; title: string; eyebrow: string }> = {
  call: { label: 'Call room', title: 'Call room', eyebrow: 'Live workspace' },
  transcript: { label: 'Transcript', title: 'Live transcript', eyebrow: 'Conversation feed' },
  insights: { label: 'Insights', title: 'Meeting insights', eyebrow: 'Notes & analytics' },
  settings: { label: 'Settings', title: 'Workspace settings', eyebrow: 'Preferences' },
};

function parseHashPage(): WorkspacePage {
  const hash = window.location.hash.replace(/^#/, '');
  if (hash === 'call' || hash === 'transcript' || hash === 'insights' || hash === 'settings') {
    return hash;
  }
  return 'call';
}

const HTTP_URL = import.meta.env.VITE_BACKEND_HTTP_URL || 'http://127.0.0.1:8000';
const WS_URL = import.meta.env.VITE_BACKEND_WS_URL || 'ws://127.0.0.1:8000/ws';

function isPending(event: AttentionEvent) {
  if (
    !event.requires_attention ||
    event.acknowledged ||
    event.notification_status === 'dismissed' ||
    event.notification_status === 'suppressed' ||
    event.notification_recommendation === 'suppress'
  ) {
    return false;
  }
  if (event.snoozed_until && event.snoozed_until > Date.now() / 1000) {
    return false;
  }
  return true;
}

export function App() {
  const { backendStatus, statusInfo, restartBackend } = useBackendSupervisor();

  const {
    status,
    latency,
    logs,
    connect,
    sendMessage,
    sendPing,
    clearLogs,
    subscribe,
    url,
  } = useWebSocket(WS_URL);

  const [page, setPage] = useState<WorkspacePage>(parseHashPage);
  const [sample, setSample] = useState(false);
  const [simulatorOpen, setSimulatorOpen] = useState(false);
  const [catchUpOpen, setCatchUpOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [toast, setToast] = useState('');
  const [busy, setBusy] = useState(false);
  const [audioSource, setAudioSource] = useState<'meet' | 'desktop'>('meet');
  const [meetCode, setMeetCode] = useState('');
  const [meetCapture, setMeetCapture] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [pending, setPending] = useState<AttentionEvent[]>([]);
  const [hudVisible, setHudVisible] = useState<boolean>(false);
  const [micState, setMicState] = useState<StreamState>('idle');
  const [micLevel, setMicLevel] = useState<number>(-60);
  const [sysAudioState, setSysAudioState] = useState<StreamState>('idle');
  const [sysAudioLevel, setSysAudioLevel] = useState<number>(-60);
  const [selectedMic, setSelectedMic] = useState('');
  const [selectedSpk, setSelectedSpk] = useState('');
  const [transcriptionState, setTranscriptionState] = useState<TranscriptionState>('stopped');
  const [currentSpeaker, setCurrentSpeaker] = useState<string>('');
  const [lastSegmentId, setLastSegmentId] = useState<string | null>(null);
  const [hasSessionData, setHasSessionData] = useState(false);
  const [insightsBadge, setInsightsBadge] = useState(0);
  const [systemInfo, setSystemInfo] = useState<SystemInfoResponse | null>(null);
  const latestEvent = pending[0] ?? null;
  const pendingCount = pending.length;
  const [highlightEventId, setHighlightEventId] = useState<string | null>(null);

  const [appPrefs, setAppPrefs] = useState<AppPreferences>({
    minimize_to_tray: true,
    run_on_startup: false,
  });

  const [showModelSetup, setShowModelSetup] = useState<boolean>(false);
  const [conversationVersion, setConversationVersion] = useState(0);
  const [isFirstRun, setIsFirstRun] = useState<boolean>(false);
  const [modelsRequiredReady, setModelsRequiredReady] = useState<boolean>(true);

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

  const dispatcherRef = useRef<NotificationDispatcher | null>(null);
  const attentionPanelRef = useRef<HTMLDivElement | null>(null);
  const toastTimerRef = useRef<number | null>(null);

  const notify = useCallback((message: string) => {
    setToast(message);
    if (toastTimerRef.current) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(''), 2800);
  }, []);

  // Sync document title and URL hash with active page
  useEffect(() => {
    document.title = `CallRizer · ${PAGE_META[page].label}`;
    if (window.location.hash !== `#${page}`) {
      window.history.replaceState(null, '', `#${page}`);
    }
  }, [page]);

  useEffect(() => {
    const onHash = () => setPage(parseHashPage());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  // Deep-link navigation handler
  const handleNavigate = useCallback((target: NavigationTarget) => {
    setPage('call');
    if (isTauri()) void invoke('show_main_window').catch(console.warn);
    setHighlightEventId(target.id);
    requestAnimationFrame(() => attentionPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }, []);

  useEffect(() => {
    const dispatcher = new NotificationDispatcher(HTTP_URL, handleNavigate);
    dispatcherRef.current = dispatcher;
    return () => dispatcher.dispose();
  }, [handleNavigate]);

  // Initial hydration on WebSocket connect
  useEffect(() => {
    if (status !== 'connected') return;
    const controller = new AbortController();
    const read = async (path: string) => {
      const response = await localFetch(HTTP_URL + path, { signal: controller.signal });
      if (!response.ok) throw new Error(path);
      return response.json();
    };
    void read('/system/info').then(setSystemInfo).catch(console.debug);
    void read('/attention/preferences').then(setPreferences).catch(console.debug);
    void read('/system/models').then((data: SystemModelsResponse) => {
      setModelsRequiredReady(data.required_ready);
      setIsFirstRun(!data.required_ready);
    }).catch(console.debug);
    void read('/transcription/status').then((data) => setTranscriptionState(data.system_audio.state)).catch(console.debug);
    void read('/audio/status').then((data) => {
      setMicState(data.microphone.state);
      setSysAudioState(data.system_audio.state);
      setMeetCapture(data.system_audio.device_name === 'Google Meet tab');
    }).catch(console.debug);
    void read('/intelligence/status').then((data) => {
      setInsightsBadge((data.active_tasks || 0) + (data.total_decisions || 0));
      if ((data.total_tasks || 0) > 0 || (data.total_questions || 0) > 0) setHasSessionData(true);
    }).catch(console.debug);
    void read('/intelligence/segments').then((segs) => {
      if (Array.isArray(segs) && segs.length > 0) {
        setHasSessionData(true);
        setLastSegmentId(segs[segs.length - 1].id);
      }
    }).catch(console.debug);

    const changes = new Map<string, AttentionEvent>();
    let reset = false;
    const stopBuffering = subscribe((msg) => {
      if (msg.type === 'session_cleared' || (msg.type === 'attention_status' && msg.payload?.total_events === 0)) {
        reset = true;
        changes.clear();
      } else if (msg.type.startsWith('attention_event') && msg.payload?.attention_event_id) {
        const event = msg.payload as AttentionEvent;
        changes.set(event.attention_event_id, event);
      }
    });
    void read('/attention/events?limit=200').then((events: AttentionEvent[]) => {
      const snapshot = new Map((reset ? [] : events).map((event) => [event.attention_event_id, event]));
      changes.forEach((event, id) => snapshot.set(id, event));
      setPending([...snapshot.values()].filter(isPending).sort((a, b) => b.created_at - a.created_at));
    }).catch(console.debug).finally(stopBuffering);
    return () => {
      controller.abort();
      stopBuffering();
    };
  }, [status, subscribe, conversationVersion]);

  const clearConversation = useCallback(() => {
    setPending([]);
    setCurrentSpeaker('');
    setLastSegmentId(null);
    setHasSessionData(false);
    setInsightsBadge(0);
    setConfirmClear(false);
    setHighlightEventId(null);
    setSample(false);
    clearLogs();
    setConversationVersion((version) => version + 1);
    dispatcherRef.current?.clearConversation();
  }, [clearLogs]);

  // WebSocket event subscription
  useEffect(() => {
    const unsubscribe = subscribe((msg: WebSocketMessage) => {
      if (msg.type === 'session_cleared') {
        clearConversation();
      } else if (msg.type === 'audio_status') {
        const payload = msg.payload as any;
        if (payload?.microphone) setMicState(payload.microphone.state);
        if (payload?.system_audio) {
          setSysAudioState(payload.system_audio.state);
          setMeetCapture(payload.system_audio.device_name === 'Google Meet tab');
        }
      } else if (msg.type === 'audio_level') {
        const payload = msg.payload as any;
        if (payload?.microphone) setMicLevel(payload.microphone.db ?? -60);
        if (payload?.system_audio) setSysAudioLevel(payload.system_audio.db ?? -60);
      } else if (msg.type === 'transcription_status') {
        const payload = msg.payload as any;
        if (payload?.system_audio) {
          setTranscriptionState(payload.system_audio.state);
          if (payload.active) setMeetCode('');
        }
      } else if (msg.type === 'transcript_final') {
        const seg = msg.payload as any;
        setHasSessionData(true);
        if (seg?.id) setLastSegmentId(seg.id);
        if (seg?.speaker_display_name) setCurrentSpeaker(seg.speaker_display_name);
      } else if (msg.type === 'task_detected' || msg.type === 'decision_detected') {
        setHasSessionData(true);
        setInsightsBadge((n) => n + 1);
      } else if (msg.type === 'attention_event' || msg.type === 'attention_event_updated') {
        const ev = msg.payload as AttentionEvent;
        if (isPending(ev)) {
          setSample(false);
          setHasSessionData(true);
          setPending((prev) => [ev, ...prev.filter((item) => item.attention_event_id !== ev.attention_event_id)]);
        } else {
          setPending((prev) => prev.filter((item) => item.attention_event_id !== ev.attention_event_id));
        }
        if (ev.notification_status === 'recommended' || ev.notification_status === 'pending') {
          void dispatcherRef.current?.dispatch(ev, preferences);
        }
      } else if (msg.type === 'attention_preferences_updated') {
        setPreferences(msg.payload as AttentionPreferences);
      } else if (msg.type === 'attention_status' && msg.payload?.total_events === 0) {
        setPending([]);
      } else if (msg.type === 'attention_event_acknowledged') {
        const ev = msg.payload as AttentionEvent;
        if (ev.acknowledged || ev.notification_status === 'dismissed') {
          setPending((prev) => prev.filter((item) => item.attention_event_id !== ev.attention_event_id));
        }
      } else if (msg.type === 'model_status' || msg.type === 'model_initialization_completed') {
        const payload = msg.payload as any;
        if (payload?.required_ready !== undefined) {
          setModelsRequiredReady(payload.required_ready);
        }
      }
    });

    return () => unsubscribe();
  }, [subscribe, preferences, clearConversation]);

  // Load Tauri app preferences
  useEffect(() => {
    if (isTauri()) {
      invoke<AppPreferences>('get_app_preferences')
        .then((p) => { if (p) setAppPrefs(p); })
        .catch((err) => console.debug('Failed to get app preferences:', err));
    }
  }, []);

  // Listen to system tray actions from Tauri
  useEffect(() => {
    if (!isTauri()) return;
    let unlistenAction: UnlistenFn | undefined;
    const navigation = listen<string>('open-attention-event', (event) => handleNavigate({ type: 'attention', id: event.payload }));
    let unlistenError: UnlistenFn | undefined;
    const setupListeners = async () => {
      try {
        unlistenAction = await listen<string>('tray-action', (event) => {
          const action = event.payload;
          if (action === 'show-hud') setHudVisible(true);
          else if (action === 'hide-hud') setHudVisible(false);
          else if (action === 'open-settings') setPage('settings');
          else if (action === 'start-capture-success') {
            setMicState('running');
            setSysAudioState('running');
          } else if (action === 'stop-capture-success') {
            setMicState('idle');
            setSysAudioState('idle');
          } else if (action === 'enable-quiet-success') {
            setPreferences((prev) => ({ ...prev, quiet_mode: true }));
          } else if (action === 'disable-quiet-success') {
            setPreferences((prev) => ({ ...prev, quiet_mode: false }));
          }
        });
        unlistenError = await listen<string>('tray-action-error', (event) => console.warn('Tray action error:', event.payload));
      } catch (err) {
        console.debug('Tauri tray listener setup error:', err);
      }
    };
    void setupListeners();
    return () => {
      void navigation.then((remove) => remove()).catch(console.warn);
      unlistenAction?.();
      unlistenError?.();
    };
  }, [handleNavigate]);

  const handleToggleMinimizeToTray = async () => {
    const updated: AppPreferences = { ...appPrefs, minimize_to_tray: !appPrefs.minimize_to_tray };
    setAppPrefs(updated);
    if (isTauri()) {
      try {
        await invoke('set_app_preferences', { prefs: updated });
      } catch (err) {
        console.error('Failed to set app preferences:', err);
      }
    }
  };

  const handleExitApp = async () => {
    if (isTauri()) {
      try {
        await invoke('exit_app');
      } catch (err) {
        console.error('Failed to trigger exit_app:', err);
      }
    } else {
      window.close();
    }
  };

  const saveAlertPreferences = useCallback(async (updated: Partial<AttentionPreferences>) => {
    try {
      const res = await localFetch(HTTP_URL + '/attention/preferences', {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updated),
      });
      if (!res.ok) throw new Error('Could not save alert settings.');
      if (updated.show_popup_details === false) dispatcherRef.current?.clearConversation();
      setPreferences(await res.json());
      notify('Alert setting updated');
    } catch {
      setFeedback('Alert settings could not be saved. Check the local connection.');
    }
  }, [notify]);

  const handleToggleQuietMode = useCallback(() => {
    void saveAlertPreferences({ quiet_mode: !preferences.quiet_mode });
  }, [saveAlertPreferences, preferences.quiet_mode]);

  const exportQuickRecap = useCallback(async (format: 'md' | 'slack') => {
    const res = await localFetch(`${HTTP_URL}/intelligence/recap`);
    if (!res.ok) return;
    const latest: SessionRecap = await res.json();
    if (format === 'md') {
      downloadTextFile(`callrizer-recap-${new Date().toISOString().slice(0, 10)}.md`, buildMarkdownRecap(latest), 'text/markdown');
      notify('Markdown recap downloaded');
    } else {
      await navigator.clipboard.writeText(buildSlackRecap(latest));
      notify('Slack recap copied to clipboard');
    }
  }, [notify]);

  const bookmarkLatest = useCallback(async () => {
    if (!lastSegmentId) {
      notify('No spoken line to bookmark yet');
      return;
    }
    const res = await localFetch(`${HTTP_URL}/intelligence/segments/${lastSegmentId}/bookmark`, { method: 'POST' });
    if (res.ok) {
      const updated = await res.json();
      notify(updated.bookmarked ? 'Latest moment bookmarked' : 'Bookmark removed');
    }
  }, [lastSegmentId, notify]);

  const connected = status === 'connected';
  const listening = connected && transcriptionState === 'running' && sysAudioState === 'running';
  const sessionActive = transcriptionState === 'running' || transcriptionState === 'initializing';

  useEffect(() => {
    if (!meetCode) return;
    const timeout = window.setTimeout(() => setMeetCode(''), 120000);
    return () => window.clearTimeout(timeout);
  }, [meetCode]);

  const executeStopAndClear = useCallback(async () => {
    setBusy(true);
    setConfirmClear(false);
    try {
      const res = await localFetch(HTTP_URL + '/transcription/stop', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({}),
      });
      if (!res.ok) throw new Error('Could not stop listening.');
      const state = await res.json();
      setTranscriptionState(state.system_audio.state);
      setMeetCode('');
      clearConversation();
      notify('Session stopped and cleared from memory');
    } catch (error) {
      setFeedback(error instanceof Error ? error.message : 'Check the local service.');
    } finally {
      setBusy(false);
    }
  }, [clearConversation, notify]);

  const changeSession = async () => {
    setFeedback('');
    if ((sessionActive || meetCapture) && hasSessionData) {
      setConfirmClear(true);
      return;
    }
    if (!sessionActive && !meetCode && !modelsRequiredReady) {
      setShowModelSetup(true);
      return;
    }
    if (!sessionActive && preferences.enable_native_notifications) {
      void dispatcherRef.current?.init();
    }
    setBusy(true);
    const post = async (path: string, body: object = {}) => {
      const res = await localFetch(HTTP_URL + path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'Could not change listening state.');
      return res.json();
    };
    try {
      if (sessionActive || meetCapture || meetCode) {
        const state = await post('/transcription/stop');
        setTranscriptionState(state.system_audio.state);
        setMeetCode('');
        clearConversation();
      } else if (audioSource === 'meet') {
        const pairing = await post('/meet/pair');
        setMeetCode(pairing.code);
        setSample(false);
      } else {
        const state = await post('/transcription/start', {
          microphone_id: selectedMic || null,
          speaker_id: selectedSpk || null,
        });
        setTranscriptionState(state.system_audio.state);
        setSample(false);
      }
    } catch (error) {
      setFeedback(error instanceof Error ? error.message : 'Check the local service.');
    } finally {
      setBusy(false);
    }
  };

  const handleFocusMainApp = () => window.focus();
  const handleModelsReady = useCallback(() => setModelsRequiredReady(true), []);

  // Global Command Palette commands
  const commands = useMemo<CommandItem[]>(() => [
    { id: 'go-call', label: 'Go to Call room', shortcut: '1', keywords: 'home alerts monitor', run: () => setPage('call') },
    { id: 'go-transcript', label: 'Go to Transcript', shortcut: '2', keywords: 'live speech search speakers', run: () => setPage('transcript') },
    { id: 'go-insights', label: 'Go to Insights', shortcut: '3', keywords: 'tasks questions decisions recap export', run: () => setPage('insights') },
    { id: 'go-settings', label: 'Go to Settings', shortcut: '4', keywords: 'identity watchlist audio devices', run: () => setPage('settings') },
    { id: 'toggle-quiet', label: preferences.quiet_mode ? 'Disable quiet mode' : 'Enable quiet mode', shortcut: 'Q', keywords: 'mute dnd', run: handleToggleQuietMode },
    { id: 'toggle-catchup', label: 'Catch me up (recent summary)', shortcut: 'C', keywords: 'summary brief recap missed groq ai', run: () => { setPage('call'); setCatchUpOpen((v) => !v); } },
    { id: 'toggle-hud', label: hudVisible ? 'Hide floating monitor' : 'Open floating monitor', shortcut: 'M', keywords: 'mini hud overlay', run: () => setHudVisible((v) => !v) },
    ...(systemInfo?.simulator_enabled !== false
      ? [{ id: 'open-sim', label: simulatorOpen ? 'Close live call simulator' : 'Try demo call (simulator)', keywords: 'test simulate scenario demo', run: () => { setPage('call'); setSimulatorOpen((v) => !v); } }]
      : []),
    { id: 'bookmark-last', label: 'Bookmark latest utterance', shortcut: 'B', keywords: 'star pin save moment', run: () => void bookmarkLatest() },
    { id: 'copy-recap', label: 'Copy Slack session recap', keywords: 'share summary clipboard', run: () => void exportQuickRecap('slack') },
    { id: 'export-md', label: 'Download Markdown recap', keywords: 'save notes export file', run: () => void exportQuickRecap('md') },
    { id: 'open-models', label: 'Manage speech models', keywords: 'parakeet whisper vad download', run: () => setShowModelSetup(true) },
    { id: 'open-ai', label: 'Configure AI Copilot (Groq / GPT-OSS 120B)', keywords: 'groq api key openai ollama llm', run: () => setPage('settings') },
    ...(hasSessionData
      ? [{ id: 'clear-session', label: 'Clear active session data', keywords: 'reset stop wipe privacy', run: () => setConfirmClear(true) }]
      : []),
  ], [preferences.quiet_mode, handleToggleQuietMode, hudVisible, systemInfo?.simulator_enabled, simulatorOpen, bookmarkLatest, exportQuickRecap, hasSessionData]);

  // Global keyboard shortcuts
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setCommandOpen((open) => !open);
        return;
      }
      if (event.key === 'Escape') {
        setCommandOpen(false);
        setShowModelSetup(false);
        setConfirmClear(false);
        return;
      }
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || event.metaKey || event.ctrlKey || event.altKey) {
        return;
      }
      if (event.key === '1') setPage('call');
      else if (event.key === '2') setPage('transcript');
      else if (event.key === '3') setPage('insights');
      else if (event.key === '4') setPage('settings');
      else if (event.key.toLowerCase() === 'q') handleToggleQuietMode();
      else if (event.key.toLowerCase() === 'c') { setPage('call'); setCatchUpOpen((v) => !v); }
      else if (event.key.toLowerCase() === 'm') setHudVisible((v) => !v);
      else if (event.key.toLowerCase() === 'b') void bookmarkLatest();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [handleToggleQuietMode, bookmarkLatest]);

  return (
    <div className="app-container">
      <CommandPalette isOpen={commandOpen} onClose={() => setCommandOpen(false)} commands={commands} />

      <FloatingHUD
        visible={!isTauri() && hudVisible}
        onClose={() => setHudVisible(false)}
        connectionStatus={status}
        micState={micState}
        micLevel={micLevel}
        sysAudioState={sysAudioState}
        sysAudioLevel={sysAudioLevel}
        transcriptionState={transcriptionState}
        currentSpeaker={currentSpeaker}
        latestEvent={latestEvent}
        pendingCount={pendingCount}
        preferences={preferences}
        onToggleQuietMode={handleToggleQuietMode}
        onOpenEvent={(ev) => handleNavigate({ type: 'attention', id: ev.attention_event_id })}
        onFocusMainApp={handleFocusMainApp}
      />

      <FirstRunSetup
        httpUrl={HTTP_URL}
        isOpen={showModelSetup}
        onClose={() => setShowModelSetup(false)}
        isFirstRun={isFirstRun && !modelsRequiredReady}
        onModelsReady={handleModelsReady}
      />

      <header className="studio-header">
        <a
          className="studio-brand"
          href="#call"
          onClick={(e) => {
            e.preventDefault();
            setPage('call');
          }}
        >
          <span className="soundmark" aria-hidden="true"><i /><i /><i /><i /><i /></span>
          CallRizer
        </a>
        <nav aria-label="Workspace">
          {(['call', 'transcript', 'insights', 'settings'] as const).map((key) => (
            <button
              key={key}
              type="button"
              aria-current={page === key ? 'page' : undefined}
              onClick={() => setPage(key)}
            >
              {PAGE_META[key].label}
              {key === 'call' && pendingCount > 0 && (
                <span className="nav-badge-dot">{pendingCount}</span>
              )}
              {key === 'insights' && insightsBadge > 0 && (
                <span className="nav-badge-dot">{insightsBadge}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="header-right">
          <button
            type="button"
            className="cmd-trigger-btn"
            onClick={() => setCommandOpen(true)}
            aria-label="Open command palette"
          >
            <CommandIcon size={13} />
            <span className="cmd-label">Commands</span>
            <span className="cmd-kbd">⌘K</span>
          </button>
          <ConnectionBadge status={status} latency={latency} backendStatus={isTauri() ? backendStatus : undefined} />
        </div>
      </header>

      <main className="studio-main">
        <div className="studio-heading">
          <div>
            <p className="eyebrow">{PAGE_META[page].eyebrow}</p>
            <h1>{PAGE_META[page].title}</h1>
          </div>
          <div className="heading-actions">
            {page === 'call' && hasSessionData && !sessionActive && !meetCapture && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setConfirmClear(true)}
              >
                Clear session
              </button>
            )}
            {page === 'call' && (
              <button
                type="button"
                className="studio-action"
                disabled={!connected || busy}
                onClick={() => void changeSession()}
              >
                {busy
                  ? 'Please wait…'
                  : sessionActive || meetCapture
                    ? 'Stop listening'
                    : meetCode
                      ? 'Cancel connection'
                      : 'Start listening'}
              </button>
            )}
          </div>
        </div>

        {feedback && (
          <p role="alert" className="studio-error">{feedback}</p>
        )}

        {confirmClear && (
          <div className="safeguard-bar" role="alertdialog" aria-label="Save recap before clearing session">
            <p>
              <strong>Save your recap before wiping?</strong> Stopping clears all transcripts, alerts, tasks, and decisions from memory.
            </p>
            <div className="safeguard-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportQuickRecap('slack')}>
                <CopyIcon size={13} /> Copy recap
              </button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void exportQuickRecap('md')}>
                <DownloadIcon size={13} /> Export .md
              </button>
              <button type="button" className="btn btn-danger btn-sm" onClick={() => void executeStopAndClear()}>
                Stop &amp; clear now
              </button>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setConfirmClear(false)}>
                Keep session
              </button>
            </div>
          </div>
        )}

        {/* CALL ROOM */}
        <section hidden={page !== 'call'}>
          <div className="card source-bar">
            <div className="source-field">
              <label htmlFor="audio-source-select">Audio source</label>
              <select
                id="audio-source-select"
                name="audio-source-select"
                value={meetCapture ? 'meet' : sessionActive ? 'desktop' : audioSource}
                disabled={busy || sessionActive || !!meetCode || meetCapture}
                onChange={(event) => setAudioSource(event.target.value === 'meet' ? 'meet' : 'desktop')}
              >
                <option value="meet">Listen to this call only (Google Meet in Chrome)</option>
                <option value="desktop">All desktop audio and microphone</option>
              </select>
            </div>
            {meetCapture && (
              <p role="status" className="helper-copy">
                Google Meet tab connected. Other tabs and microphone are excluded.
              </p>
            )}
            {meetCode && !meetCapture && (
              <div className="pair-code-panel">
                <p>Open your Meet call in Chrome, click the CallRizer extension, then paste this single-use code (expires in 2 minutes).</p>
                <div className="pair-code-row">
                  <input
                    id="meet-code-input"
                    name="meet-code-input"
                    aria-label="Meet connection code"
                    type="text"
                    value={meetCode}
                    readOnly
                    onFocus={(event) => event.target.select()}
                  />
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() =>
                      void navigator.clipboard
                        .writeText(meetCode)
                        .then(() => notify('Pairing code copied'))
                        .catch(() => setFeedback('Select the code and copy it manually.'))
                    }
                  >
                    <CopyIcon size={13} /> Copy code
                  </button>
                </div>
              </div>
            )}
          </div>

          <CallSimulator
            httpUrl={HTTP_URL}
            isOpen={simulatorOpen}
            onClose={() => setSimulatorOpen(false)}
            onNotify={notify}
          />

          <CatchMeUpDrawer
            httpUrl={HTTP_URL}
            isOpen={catchUpOpen}
            onClose={() => setCatchUpOpen(false)}
            onNotify={notify}
          />

          <article className="signal-card">
            <div className="signal-copy" aria-live="polite">
              <span className="signal-label">
                <i />
                {latestEvent ? 'Incoming alert' : sample ? 'Sample alert' : 'Attention monitor'}
              </span>
              <h2>
                {latestEvent
                  ? latestEvent.matched_keyword
                    ? latestEvent.title
                    : latestEvent.speaker_name || 'Meeting speaker'
                  : sample
                    ? 'Maya Chen'
                    : listening
                      ? 'Listening for your turn.'
                      : 'Waiting for a call.'}
              </h2>
              <p className={latestEvent || sample ? 'spoken' : ''}>
                {latestEvent
                  ? latestEvent.spoken_text || latestEvent.description
                  : sample
                    ? '“Can you walk us through the revised launch date?”'
                    : listening
                      ? 'Directed questions, assigned tasks, and watchlist keywords will appear here.'
                      : connected
                        ? 'Start listening—or run a simulated call to watch alerts, auto-resolution, and recaps live.'
                        : 'Connect the local CallRizer service to start listening.'}
              </p>
              {latestEvent?.context_snippet && (
                <p className="signal-context-note">Before this: {latestEvent.context_snippet}</p>
              )}
              <div className="signal-actions">
                {latestEvent ? (
                  <button
                    type="button"
                    className="signal-cta-lime"
                    onClick={() => handleNavigate({ type: 'attention', id: latestEvent.attention_event_id })}
                  >
                    View alert
                  </button>
                ) : (
                  <button type="button" aria-pressed={sample} onClick={() => setSample(!sample)}>
                    {sample ? 'Close sample' : 'Preview an alert'}
                  </button>
                )}
                {connected && (
                  <button
                    type="button"
                    onClick={() => setCatchUpOpen((open) => !open)}
                  >
                    {catchUpOpen ? 'Hide catch up' : 'Catch me up'}
                  </button>
                )}
                {systemInfo?.simulator_enabled !== false && connected && (
                  <button
                    type="button"
                    className={!simulatorOpen && !latestEvent ? 'signal-cta-lime' : ''}
                    onClick={() => setSimulatorOpen((open) => !open)}
                  >
                    <SparkIcon size={14} />
                    {simulatorOpen ? 'Hide demo simulator' : 'Try demo call'}
                  </button>
                )}
                {listening && (
                  <button type="button" onClick={() => setPage('transcript')}>
                    Name callers
                  </button>
                )}
              </div>
            </div>
            <div className={'scope ' + (listening ? 'scope-live' : '')} aria-hidden="true">
              <div className="scope-ring">
                <div className="scope-ring">
                  <div className="scope-core">
                    <span className="soundmark"><i /><i /><i /><i /><i /></span>
                  </div>
                </div>
              </div>
            </div>
          </article>

          <div className="session-strip" aria-label="Session status">
            <div>
              <small>Call audio</small>
              <strong>
                {connected
                  ? sysAudioState === 'running'
                    ? sysAudioLevel > -50
                      ? 'Sound detected'
                      : 'Waiting for sound'
                    : sysAudioState === 'error'
                      ? 'Device error'
                      : 'Standby'
                  : 'Offline'}
              </strong>
              <button type="button" className="inline-link-btn" onClick={() => setPage('settings')}>
                Check audio device
              </button>
            </div>
            <div>
              <small>Transcription</small>
              <strong>{connected ? (transcriptionState === 'stopped' ? 'Standby' : transcriptionState) : 'Offline'}</strong>
              <span className="helper-copy">
                {modelsRequiredReady ? 'Models ready' : 'Setup required for live audio'}
              </span>
            </div>
            <div>
              <small>Alert delivery</small>
              <strong>{!connected ? 'Offline' : preferences.quiet_mode ? 'Quiet mode' : 'Enabled'}</strong>
              {connected && (
                <button type="button" className="inline-link-btn" onClick={handleToggleQuietMode}>
                  {preferences.quiet_mode ? 'Resume alerts' : 'Pause alerts'}
                </button>
              )}
            </div>
          </div>

          <div ref={attentionPanelRef}>
            <AttentionPanel
              key={`${connected}-${conversationVersion}`}
              httpUrl={HTTP_URL}
              subscribe={subscribe}
              highlightEventId={highlightEventId}
              notificationLabel={systemInfo?.notification_label}
              onNotify={notify}
            />
          </div>
        </section>

        {/* TRANSCRIPT */}
        <section hidden={page !== 'transcript'}>
          <p className="section-lead">
            Have each caller speak briefly, then click Rename on their speaker label. Names apply immediately to future alerts and recaps.
          </p>
          <TranscriptPanel
            key={`${connected}-${conversationVersion}`}
            httpUrl={HTTP_URL}
            subscribe={subscribe}
            sendMessage={sendMessage}
            onNotify={notify}
          />
        </section>

        {/* INSIGHTS */}
        <section hidden={page !== 'insights'}>
          <InsightsPanel
            key={`${connected}-${conversationVersion}`}
            httpUrl={HTTP_URL}
            subscribe={subscribe}
            onNotify={notify}
          />
        </section>

        {/* SETTINGS */}
        <section hidden={page !== 'settings'} className="settings-stack">
          <AISettingsCard
            httpUrl={HTTP_URL}
            connected={connected}
            onNotify={notify}
          />
          <IntelligencePanel
            key={`${connected}-${conversationVersion}`}
            httpUrl={HTTP_URL}
            subscribe={subscribe}
            onNotify={notify}
          />
          <AudioCaptureCard
            key={String(connected)}
            httpUrl={HTTP_URL}
            subscribe={subscribe}
            selectedMic={selectedMic}
            selectedSpk={selectedSpk}
            setSelectedMic={setSelectedMic}
            setSelectedSpk={setSelectedSpk}
            systemInfo={systemInfo}
          />
          <div className="card device-settings">
            <h3>Alert behavior</h3>
            <div>
              <label className="inline-setting-field" htmlFor="reply-wait-select">
                Wait after a request
                <select
                  id="reply-wait-select"
                  name="reply-wait-select"
                  value={preferences.reply_window_seconds}
                  disabled={!connected}
                  onChange={(event) => void saveAlertPreferences({ reply_window_seconds: Number(event.target.value) })}
                >
                  <option value={0}>No extra wait</option>
                  <option value={1}>1 second</option>
                  <option value={2}>2 seconds</option>
                  <option value={3}>3 seconds</option>
                  <option value={4}>4 seconds</option>
                  <option value={5}>5 seconds</option>
                </select>
              </label>
            </div>
            <div>
              <label className="pref-toggle-label" htmlFor="suppress-local-speech">
                <input
                  id="suppress-local-speech"
                  name="suppress-local-speech"
                  type="checkbox"
                  checked={preferences.suppress_on_local_speech}
                  disabled={!connected}
                  onChange={(event) => void saveAlertPreferences({ suppress_on_local_speech: event.target.checked })}
                />
                <span>Skip alerts when my microphone hears me speak</span>
              </label>
            </div>
            <p className="helper-copy">Enable this only when your meeting microphone is unmuted. Room noise can also suppress an alert.</p>
            <div>
              <label className="pref-toggle-label" htmlFor="hide-popup-details">
                <input
                  id="hide-popup-details"
                  name="hide-popup-details"
                  type="checkbox"
                  checked={!preferences.show_popup_details}
                  disabled={!connected}
                  onChange={(event) => void saveAlertPreferences({ show_popup_details: !event.target.checked })}
                />
                <span>Hide names and quotes in pop-ups and the floating monitor (screen-share privacy)</span>
              </label>
            </div>
            <p className="helper-copy">Changes save immediately.</p>
          </div>
          <div className="card device-settings">
            <h3>Desktop controls</h3>
            <div>
              <button type="button" className="btn btn-secondary" onClick={() => setShowModelSetup(true)}>
                Speech models
              </button>
              {isTauri() && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => {
                    setFeedback('');
                    void dispatcherRef.current
                      ?.previewDesktopAlert()
                      .catch((error) => setFeedback(`Could not show the test alert: ${error}`));
                  }}
                >
                  Test desktop pop-up
                </button>
              )}
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() =>
                  isTauri()
                    ? void invoke('show_hud_window').catch(() => setFeedback('Could not open the floating monitor.'))
                    : setHudVisible(!hudVisible)
                }
              >
                {!isTauri() && hudVisible ? 'Hide' : 'Open'} floating monitor
              </button>
              {isTauri() && (
                <>
                  <label className="pref-toggle-label" htmlFor="minimize-to-tray">
                    <input
                      id="minimize-to-tray"
                      name="minimize-to-tray"
                      type="checkbox"
                      checked={appPrefs.minimize_to_tray}
                      onChange={handleToggleMinimizeToTray}
                    />
                    <span>Minimize to tray</span>
                  </label>
                  <button type="button" className="btn btn-secondary" onClick={handleExitApp}>
                    Exit CallRizer
                  </button>
                </>
              )}
            </div>
          </div>
          <details
            onToggle={(e) => setDiagnosticsOpen((e.currentTarget as HTMLDetailsElement).open)}
          >
            <summary>Service diagnostics</summary>
            <div className="settings-stack">
              <HealthCard
                httpUrl={HTTP_URL}
                supervisorInfo={statusInfo}
                onRestartBackend={restartBackend}
                active={diagnosticsOpen}
              />
              <MessageConsole
                status={status}
                logs={logs}
                onSendMessage={sendMessage}
                onSendPing={sendPing}
                onClearLogs={clearLogs}
                onReconnect={connect}
                wsUrl={url}
              />
            </div>
          </details>
        </section>
      </main>

      {toast && (
        <div className="studio-toast" role="status" aria-live="polite">
          {toast}
        </div>
      )}

      <footer className="studio-footer">
        <span>CallRizer{systemInfo ? ` v${systemInfo.version} · ${systemInfo.os_label}` : ''}</span>
        <span>On-device speech processing · Press ⌘K for quick actions</span>
      </footer>
    </div>
  );
}

export default App;

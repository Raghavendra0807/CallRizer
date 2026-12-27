import { localFetch } from './services/localConnection';
import { useState, useEffect, useRef, useCallback } from 'react';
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
import { AttentionPanel } from './components/AttentionPanel';
import { FloatingHUD } from './components/FloatingHUD';
import { FirstRunSetup } from './components/FirstRunSetup';
import { MessageConsole } from './components/MessageConsole';
import { NotificationDispatcher, NavigationTarget } from './services/NotificationDispatcher';
import {
  AppPreferences,
  AttentionEvent,
  AttentionPreferences,
  StreamState,
  SystemModelsResponse,
  TranscriptionState,
  WebSocketMessage,
} from './types';

const HTTP_URL = import.meta.env.VITE_BACKEND_HTTP_URL || 'http://127.0.0.1:8000';
const WS_URL = import.meta.env.VITE_BACKEND_WS_URL || 'ws://127.0.0.1:8000/ws';

function isPending(event: AttentionEvent) {
  return event.requires_attention && !event.acknowledged && event.notification_status !== 'dismissed';
}

export function App() {
  const {
    backendStatus,
    statusInfo,
    restartBackend,
  } = useBackendSupervisor();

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

  const [page, setPage] = useState<'call' | 'transcript' | 'settings'>('call');
  const [sample, setSample] = useState(false);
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
  const latestEvent = pending[0] ?? null;
  const pendingCount = pending.length;
  const [highlightEventId, setHighlightEventId] = useState<string | null>(null);

  // Phase 7 Desktop Tray & Lifecycle Preferences
  const [appPrefs, setAppPrefs] = useState<AppPreferences>({
    minimize_to_tray: true,
    run_on_startup: false,
  });

  // Phase 7 Prompt 4: First-Run & Model Management State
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

  // Deep-link navigation handler
  const handleNavigate = useCallback((target: NavigationTarget) => {
    setPage('call');
    if (isTauri()) void invoke('show_main_window').catch(console.warn);
    setHighlightEventId(target.id);
    requestAnimationFrame(() => attentionPanelRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }, []);

  // Initialize notification dispatcher
  useEffect(() => {
    const dispatcher = new NotificationDispatcher(HTTP_URL, handleNavigate);
    dispatcherRef.current = dispatcher;
    return () => dispatcher.dispose();
  }, [handleNavigate]);

  useEffect(() => {
    if (status !== 'connected') return;
    const controller = new AbortController();
    const read = async (path: string) => {
      const response = await localFetch(HTTP_URL + path, { signal: controller.signal });
      if (!response.ok) throw new Error(path);
      return response.json();
    };
    void read('/attention/preferences').then(setPreferences).catch(console.debug);
    void read('/system/models').then((data: SystemModelsResponse) => {
      setModelsRequiredReady(data.required_ready);
      setIsFirstRun(!data.required_ready);
    }).catch(console.debug);
    void read('/transcription/status').then(data => setTranscriptionState(data.system_audio.state)).catch(console.debug);
    void read('/audio/status').then(data => {
      setMicState(data.microphone.state);
      setSysAudioState(data.system_audio.state);
      setMeetCapture(data.system_audio.device_name === 'Google Meet tab');
    }).catch(console.debug);
    const changes = new Map<string, AttentionEvent>();
    let reset = false;
    const stopBuffering = subscribe(msg => {
      if (msg.type === 'session_cleared' || (msg.type === 'attention_status' && msg.payload?.total_events === 0)) {
        reset = true;
        changes.clear();
      } else if (msg.type.startsWith('attention_event') && msg.payload?.attention_event_id) {
        const event = msg.payload as AttentionEvent;
        changes.set(event.attention_event_id, event);
      }
    });
    void read('/attention/events?limit=200').then((events: AttentionEvent[]) => {
      const snapshot = new Map((reset ? [] : events).map(event => [event.attention_event_id, event]));
      changes.forEach((event, id) => snapshot.set(id, event));
      setPending([...snapshot.values()].filter(isPending).sort((a, b) => b.created_at - a.created_at));
    }).catch(console.debug).finally(stopBuffering);
    return () => { controller.abort(); stopBuffering(); };
  }, [status, subscribe, conversationVersion]);

  const clearConversation = useCallback(() => {
    setPending([]);
    setCurrentSpeaker('');
    setHighlightEventId(null);
    setSample(false);
    clearLogs();
    setConversationVersion(version => version + 1);
    dispatcherRef.current?.clearConversation();
  }, [clearLogs]);
  // Listen to WebSocket events for HUD & Notifications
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
        if (seg?.speaker_display_name) {
          setCurrentSpeaker(seg.speaker_display_name);
        }
      } else if (msg.type === 'attention_event' || msg.type === 'attention_event_updated') {
        const ev = msg.payload as AttentionEvent;
        if (isPending(ev)) {
          setSample(false);
          setPending(prev => [ev, ...prev.filter(item => item.attention_event_id !== ev.attention_event_id)]);
        } else setPending(prev => prev.filter(item => item.attention_event_id !== ev.attention_event_id));
        // Dispatch to native Windows desktop notification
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
          setPending(prev => prev.filter(item => item.attention_event_id !== ev.attention_event_id));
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

  // Load Tauri app preferences (e.g. minimize_to_tray)
  useEffect(() => {
    if (isTauri()) {
      invoke<AppPreferences>('get_app_preferences')
        .then((p) => {
          if (p) setAppPrefs(p);
        })
        .catch((err) => console.debug('Failed to get app preferences:', err));
    }
  }, []);

  // Listen to system tray actions from Tauri
  useEffect(() => {
    if (!isTauri()) return;

    let unlistenAction: UnlistenFn | undefined;
    const navigation = listen<string>('open-attention-event', event => handleNavigate({ type: 'attention', id: event.payload }));
    let unlistenError: UnlistenFn | undefined;

    const setupListeners = async () => {
      try {
        unlistenAction = await listen<string>('tray-action', (event) => {
          const action = event.payload;
          if (action === 'show-hud') {
            setHudVisible(true);
          } else if (action === 'hide-hud') {
            setHudVisible(false);
          } else if (action === 'open-settings') {
            setPage('settings');
          } else if (action === 'start-capture-success') {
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

        unlistenError = await listen<string>('tray-action-error', (event) => {
          console.warn('Tray action error:', event.payload);
        });
      } catch (err) {
        console.debug('Tauri tray listener setup error:', err);
      }
    };

    setupListeners();

    return () => {
      void navigation.then(remove => remove()).catch(console.warn);
      unlistenAction?.();
      unlistenError?.();
    };
  }, []);

  // Toggle minimize to tray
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

  // Full clean application exit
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

  // Quiet mode toggle
  const saveAlertPreferences = async (updated: Partial<AttentionPreferences>) => {
    try {
      const res = await localFetch(HTTP_URL + '/attention/preferences', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updated),
      });
      if (!res.ok) throw new Error('Could not save alert settings.');
      if (updated.show_popup_details === false) dispatcherRef.current?.clearConversation();
      setPreferences(await res.json());
    } catch { setFeedback('Alert settings could not be saved. Check the local connection.'); }
  };
  const handleToggleQuietMode = () => saveAlertPreferences({ quiet_mode: !preferences.quiet_mode });

  const connected = status === 'connected';
  const listening = connected && transcriptionState === 'running' && sysAudioState === 'running';
  const sessionActive = transcriptionState === 'running' || transcriptionState === 'initializing';
  useEffect(() => {
    if (!meetCode) return;
    const timeout = window.setTimeout(() => setMeetCode(''), 120000);
    return () => window.clearTimeout(timeout);
  }, [meetCode]);
  const changeSession = async () => {
    setFeedback('');
    if (!sessionActive && !meetCode && !modelsRequiredReady) { setShowModelSetup(true); return; }
    if (!sessionActive && preferences.enable_native_notifications) void dispatcherRef.current?.init();
    setBusy(true);
    const post = async (path: string, body: object = {}) => {
      const res = await localFetch(HTTP_URL + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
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
        const state = await post('/transcription/start', { microphone_id: selectedMic || null, speaker_id: selectedSpk || null });
        setTranscriptionState(state.system_audio.state);
        setSample(false);
      }
    } catch (error) { setFeedback(error instanceof Error ? error.message : 'Check the local service.'); }
    finally { setBusy(false); }
  };

  const handleFocusMainApp = () => {
    window.focus();
  };
  const handleModelsReady = useCallback(() => setModelsRequiredReady(true), []);

  return (
    <div className="app-container">
      {/* Floating Desktop HUD */}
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

      {/* First-Run Setup & Model Management Modal */}
      <FirstRunSetup
        httpUrl={HTTP_URL}
        isOpen={showModelSetup}
        onClose={() => setShowModelSetup(false)}
        isFirstRun={isFirstRun && !modelsRequiredReady}
        onModelsReady={handleModelsReady}
      />

      <header className="studio-header">
        <a className="studio-brand" href="#call" onClick={() => setPage('call')}><span className="soundmark" aria-hidden="true"><i/><i/><i/><i/><i/></span>CallRizer</a>
        <nav aria-label="Workspace">
          {(['call','transcript','settings'] as const).map((key, index) =>
            <button key={key} aria-current={page === key ? 'page' : undefined} onClick={() => setPage(key)}>{['Call room','Transcript','Settings'][index]}</button>)}
        </nav>
        <ConnectionBadge status={status} latency={latency} backendStatus={isTauri() ? backendStatus : undefined}/>
      </header>
      <main className="studio-main">
        <div className="studio-heading"><div><p className="eyebrow">Personal workspace</p>
          <h1>{page === 'call' ? 'Call room' : page === 'transcript' ? 'Live transcript' : 'Workspace settings'}</h1></div>
          {page === 'call' && <button className="studio-action" disabled={!connected || busy} onClick={changeSession}>{busy ? 'Please wait…' : sessionActive || meetCapture ? 'Stop listening' : meetCode ? 'Cancel connection' : 'Start listening'}</button>}
        </div>
        {feedback && <p role="alert" className="studio-error">{feedback}</p>}
        <section hidden={page !== 'call'}>
          <div className="card device-settings">
            <label>Audio source <select value={meetCapture ? 'meet' : sessionActive ? 'desktop' : audioSource} disabled={busy || sessionActive || !!meetCode || meetCapture} onChange={event => setAudioSource(event.target.value === 'meet' ? 'meet' : 'desktop')}>
              <option value="meet">Listen to this call only (Google Meet in Chrome)</option>
              <option value="desktop">All desktop audio and microphone</option>
            </select></label>
            {meetCapture && <p role="status">Google Meet tab connected. Other tabs and the microphone are excluded.</p>}
            {meetCode && !meetCapture && <div>
              <p>Open your Meet call in Chrome, click the CallRizer extension, then paste this single-use code. It expires in two minutes.</p>
              <input aria-label="Meet connection code" value={meetCode} readOnly onFocus={event => event.target.select()}/>
              <button type="button" className="btn btn-secondary" onClick={() => void navigator.clipboard.writeText(meetCode).catch(() => setFeedback('Select the code and press Ctrl+C to copy it.'))}>Copy code</button>
            </div>}
          </div>
          <article className="signal-card">
            <div className="signal-copy" aria-live="polite">
              <span className="signal-label"><i/>{latestEvent ? 'Incoming alert' : sample ? 'Sample alert' : 'Attention monitor'}</span>
              <h2>{latestEvent ? latestEvent.speaker_name || 'Meeting speaker' : sample ? 'Maya Chen' : listening ? 'Listening for your turn.' : 'Waiting for a call.'}</h2>
              <p className={latestEvent || sample ? 'spoken' : ''}>{latestEvent ? latestEvent.spoken_text || latestEvent.description : sample ? '“Can you walk us through the revised launch date?”' : listening ? 'Directed questions and requests will appear here.' : connected ? 'Start listening to see who needs you and what they said.' : 'Connect the local CallRizer service to start listening.'}</p>
              {latestEvent ? <button onClick={() => handleNavigate({type:'attention', id:latestEvent.attention_event_id})}>View alert</button> : <button aria-pressed={sample} onClick={() => setSample(!sample)}>{sample ? 'Close sample' : 'Preview an alert'}</button>}
              {listening && <button onClick={() => setPage('transcript')}>Name callers</button>}
            </div>
            <div className={'scope ' + (listening ? 'scope-live' : '')} aria-hidden="true"><div className="scope-ring"><div className="scope-ring"><div className="scope-core"><span className="soundmark"><i/><i/><i/><i/><i/></span></div></div></div></div>
          </article>
          <div className="session-strip" aria-label="Session status">
            <div><small>Call audio</small><strong>{connected ? sysAudioState === 'running' ? sysAudioLevel > -50 ? 'Sound detected' : 'Waiting for sound' : sysAudioState === 'error' ? 'Device error' : 'Standby' : 'Offline'}</strong><button type="button" onClick={() => setPage('settings')}>Check audio device</button></div>
            <div><small>Transcription</small><strong>{connected ? transcriptionState : 'Offline'}</strong></div>
            <div><small>Alert delivery</small><strong>{!connected ? 'Offline' : preferences.quiet_mode ? 'Quiet mode' : 'Enabled'}</strong></div>
          </div>
          <div ref={attentionPanelRef}><AttentionPanel key={`${connected}-${conversationVersion}`} httpUrl={HTTP_URL} subscribe={subscribe} highlightEventId={highlightEventId}/></div>
        </section>
        <section hidden={page !== 'transcript'}><p>Have each caller speak briefly, then use Rename on their speaker label. Names apply to the current listening session.</p><TranscriptPanel key={`${connected}-${conversationVersion}`} httpUrl={HTTP_URL} subscribe={subscribe} sendMessage={sendMessage}/></section>
        <section hidden={page !== 'settings'} className="settings-stack">
          <IntelligencePanel key={`${connected}-${conversationVersion}`} httpUrl={HTTP_URL} subscribe={subscribe}/>
          <AudioCaptureCard key={String(connected)} httpUrl={HTTP_URL} subscribe={subscribe} selectedMic={selectedMic} selectedSpk={selectedSpk} setSelectedMic={setSelectedMic} setSelectedSpk={setSelectedSpk}/>
          <div className="card device-settings"><h3>Alert behavior</h3>
            <label>Wait after a request <select value={preferences.reply_window_seconds} disabled={!connected} onChange={event => void saveAlertPreferences({ reply_window_seconds: Number(event.target.value) })}>
              <option value={0}>No extra wait</option><option value={1}>1 second</option><option value={2}>2 seconds</option><option value={3}>3 seconds</option><option value={4}>4 seconds</option><option value={5}>5 seconds</option>
            </select></label>
            <div><label><input type="checkbox" checked={preferences.suppress_on_local_speech} disabled={!connected} onChange={event => void saveAlertPreferences({ suppress_on_local_speech: event.target.checked })}/> Skip alerts when my microphone hears me speak</label></div>
            <p>Enable this only when your meeting microphone is unmuted. Room speech can also suppress an alert.</p>
            <div><label><input type="checkbox" checked={!preferences.show_popup_details} disabled={!connected} onChange={event => void saveAlertPreferences({ show_popup_details: !event.target.checked })}/> Hide names and quotes in pop-ups and the floating monitor</label></div>
          </div>
          <div className="card device-settings"><h3>Desktop controls</h3><div>
            <button className="btn btn-secondary" onClick={() => setShowModelSetup(true)}>Speech models</button>
            {isTauri() && <button className="btn btn-secondary" onClick={() => {
              setFeedback('');
              void dispatcherRef.current?.previewDesktopAlert().catch(error => setFeedback(`Could not show the test alert: ${error}`));
            }}>Test desktop pop-up</button>}
            <button className="btn btn-secondary" onClick={() => isTauri() ? void invoke('show_hud_window').catch(() => setFeedback('Could not open the floating monitor.')) : setHudVisible(!hudVisible)}>{!isTauri() && hudVisible ? 'Hide' : 'Open'} floating monitor</button>
            {isTauri() && <><label><input type="checkbox" checked={appPrefs.minimize_to_tray} onChange={handleToggleMinimizeToTray}/> Minimize to tray</label><button className="btn btn-secondary" onClick={handleExitApp}>Exit CallRizer</button></>}
          </div></div>
          <details><summary>Service diagnostics</summary><HealthCard httpUrl={HTTP_URL} supervisorInfo={statusInfo} onRestartBackend={restartBackend}/><MessageConsole status={status} logs={logs} onSendMessage={sendMessage} onSendPing={sendPing} onClearLogs={clearLogs} onReconnect={connect} wsUrl={url}/></details>
        </section>
      </main>
      <footer className="studio-footer"><span>CallRizer</span><span>On-device speech processing</span></footer>
    </div>
  );
}

export default App;

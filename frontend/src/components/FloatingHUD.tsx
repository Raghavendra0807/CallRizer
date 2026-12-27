import { useEffect, useRef, useState } from 'react';
import { getCurrentWindow } from '@tauri-apps/api/window';
import type { AttentionEvent, AttentionPreferences, ConnectionState, StreamState, TranscriptionState } from '../types';
import './FloatingHUD.css';

interface FloatingHUDProps {
  visible?: boolean;
  desktopWindow?: boolean;
  onClose?: () => void;
  connectionStatus: ConnectionState;
  micState: StreamState;
  micLevel: number;
  sysAudioState: StreamState;
  sysAudioLevel: number;
  transcriptionState: TranscriptionState;
  currentSpeaker: string;
  latestEvent: AttentionEvent | null;
  pendingCount: number;
  preferences: Pick<AttentionPreferences, 'quiet_mode' | 'show_popup_details'>;
  onToggleQuietMode: () => void;
  onOpenEvent: (event: AttentionEvent) => void;
  onFocusMainApp: () => void;
}

export function FloatingHUD({
  visible = true, desktopWindow = false, onClose, connectionStatus, sysAudioState, transcriptionState,
  currentSpeaker, latestEvent, pendingCount, preferences, onToggleQuietMode, onOpenEvent, onFocusMainApp,
}: FloatingHUDProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [position, setPosition] = useState<{ left: number; top: number }>();
  const box = useRef<HTMLElement>(null);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const active = connectionStatus === 'connected' && sysAudioState === 'running' && transcriptionState === 'running';
  const pending = connectionStatus === 'connected' && pendingCount > 0 && latestEvent?.requires_attention &&
    !latestEvent.acknowledged && !['dismissed', 'suppressed', 'digested'].includes(latestEvent.notification_status)
    ? latestEvent : null;
  useEffect(() => {
    if (pending?.attention_event_id) setCollapsed(false);
  }, [pending?.attention_event_id]);
  if (!visible) return null;

  const statusText = connectionStatus !== 'connected' ? 'Disconnected'
    : preferences.quiet_mode ? 'Quiet mode' : active ? 'Listening' : 'Standby';
  return (
    <aside ref={box} className={`call-hud ${desktopWindow ? 'call-hud-window' : ''}`} style={position} aria-label="CallRizer mini view">
      <header onPointerDown={e => {
        if ((e.target as HTMLElement).closest('button') || e.button !== 0) return;
        if (desktopWindow) {
          void getCurrentWindow().startDragging().catch(console.debug);
          return;
        }
        const bounds = box.current!.getBoundingClientRect();
        drag.current = { dx: e.clientX - bounds.left, dy: e.clientY - bounds.top };
        e.currentTarget.setPointerCapture(e.pointerId);
      }} onPointerMove={e => {
        if (!drag.current || !box.current) return;
        setPosition({
          left: Math.max(0, Math.min(innerWidth - box.current.offsetWidth, e.clientX - drag.current.dx)),
          top: Math.max(0, Math.min(innerHeight - box.current.offsetHeight, e.clientY - drag.current.dy)),
        });
      }} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}>
        <strong>CallRizer</strong>
        <span className="call-hud-state">{statusText}</span>
        <button type="button" onClick={onToggleQuietMode} aria-pressed={preferences.quiet_mode}
          title="Toggle quiet mode">Quiet</button>
        {!desktopWindow && <button type="button" onClick={() => setCollapsed(!collapsed)}
          aria-label={collapsed ? 'Expand mini view' : 'Collapse mini view'}>{collapsed ? '+' : '−'}</button>}
        <button type="button" onClick={onClose} aria-label="Close mini view">×</button>
      </header>
      {!collapsed && <>
        <div className="call-hud-content" aria-live="polite" aria-atomic="true">
          {pending ? <>
            <strong>{preferences.show_popup_details ? pending.speaker_name || 'Unidentified speaker' : 'CallRizer alert'}</strong>
            <p>{preferences.show_popup_details ? pending.spoken_text || pending.description : 'Open CallRizer to view the request.'}</p>
          </> : <>
            <strong>{active ? 'Waiting for your cue' : 'No active alert'}</strong>
            {active && currentSpeaker && preferences.show_popup_details && <p>Last heard from {currentSpeaker}</p>}
          </>}
        </div>
        <footer>
          <button type="button" onClick={pending ? () => onOpenEvent(pending) : onFocusMainApp}>
            {pending ? 'View alert' : 'Open workspace'}
          </button>
          {pendingCount > 0 && connectionStatus === 'connected' && <span>{pendingCount} pending</span>}
        </footer>
      </>}
    </aside>
  );
}

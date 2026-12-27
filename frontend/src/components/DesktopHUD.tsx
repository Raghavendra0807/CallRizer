import { localFetch } from '../services/localConnection';
import { useEffect, useState } from 'react';
import { emitTo } from '@tauri-apps/api/event';
import { invoke } from '@tauri-apps/api/core';
import { FloatingHUD } from './FloatingHUD';
import { useWebSocket } from '../hooks/useWebSocket';
import type { AttentionEvent, AttentionPreferences, StreamState, TranscriptionState } from '../types';

const httpUrl = import.meta.env.VITE_BACKEND_HTTP_URL || 'http://127.0.0.1:8000';

export function DesktopHUD() {
  const { status, subscribe, sendMessage } = useWebSocket();
  const [events, setEvents] = useState<AttentionEvent[]>([]);
  const [preferences, setPreferences] = useState<AttentionPreferences>();
  const [audio, setAudio] = useState<StreamState>('idle');
  const [transcription, setTranscription] = useState<TranscriptionState>('stopped');
  const [speaker, setSpeaker] = useState('');
  const [speakerNames, setSpeakerNames] = useState<Record<string, string>>({});

  useEffect(() => subscribe(({ type, payload }) => {
    if (!payload) return;
    switch (type) {
      case 'session_cleared':
        setEvents([]);
        setSpeaker('');
        setSpeakerNames({});
        break;
      case 'attention_events_response':
        setEvents(payload.events);
        break;
      case 'attention_status':
        setPreferences(payload.preferences);
        if (payload.total_events === 0) setEvents([]);
        break;
      case 'attention_preferences_updated':
        setPreferences(payload as AttentionPreferences);
        break;
      case 'attention_event':
      case 'attention_event_updated':
      case 'attention_event_acknowledged': {
        const event = payload as AttentionEvent;
        setEvents(previous => [event, ...previous.filter(item => item.attention_event_id !== event.attention_event_id)]
          .sort((a, b) => b.created_at - a.created_at).slice(0, 200));
        break;
      }
      case 'speaker_updated':
        setSpeakerNames(previous => ({ ...previous, [payload.id]: payload.display_name }));
        break;
      case 'speakers_response':
        setSpeakerNames(Object.fromEntries(payload.speakers.map((s: {id: string; display_name: string}) => [s.id, s.display_name])));
        break;
      case 'audio_status':
        setAudio(payload.system_audio?.state || 'idle');
        break;
      case 'transcription_status':
        setTranscription(payload.system_audio?.state || 'stopped');
        break;
      case 'transcript_final':
        if (payload.speaker_display_name) setSpeaker(payload.speaker_display_name);
        break;
    }
  }), [subscribe]);

  useEffect(() => {
    if (status === 'connected') {
      for (const type of ['attention_events_request', 'attention_status_request', 'audio_status_request', 'transcription_status_request', 'speakers_request']) {
        sendMessage({ type, payload: { limit: 200 } });
      }
    } else {
      setEvents([]);
      setSpeaker('');
      setSpeakerNames({});
    }
  }, [status, sendMessage]);

  const pending = events.filter(event => event.requires_attention && !event.acknowledged &&
    ['immediate', 'delayed'].includes(event.notification_recommendation) &&
    !['dismissed', 'suppressed', 'digested'].includes(event.notification_status));
  const latest = pending[0];
  const openMain = () => invoke('show_main_window').catch(console.debug);

  async function toggleQuietMode() {
    if (!preferences) return;
    const response = await localFetch(`${httpUrl}/attention/preferences`, {
      method: 'PATCH', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quiet_mode: !preferences.quiet_mode }),
    });
    if (!response.ok) throw new Error(`Quiet mode update failed (${response.status})`);
    setPreferences(await response.json());
  }

  return <FloatingHUD desktopWindow connectionStatus={status}
    micState="idle" micLevel={-60} sysAudioState={audio} sysAudioLevel={-60}
    transcriptionState={transcription} currentSpeaker={speaker}
    latestEvent={latest ? { ...latest, speaker_name: speakerNames[latest.speaker_id] || latest.speaker_name } : null}
    pendingCount={pending.length} preferences={preferences || { quiet_mode: false, show_popup_details: false }}
    onToggleQuietMode={() => { void toggleQuietMode().catch(console.debug); }}
    onClose={() => { void invoke('hide_hud_window').then(() => emitTo('main', 'tray-action', 'hide-hud')).catch(console.debug); }}
    onFocusMainApp={openMain}
    onOpenEvent={event => { void openMain().then(() => emitTo('main', 'open-attention-event', event.attention_event_id)).catch(console.debug); }}
  />;
}

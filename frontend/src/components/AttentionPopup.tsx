import { localFetch } from '../services/localConnection';
import { useEffect, useRef, useState } from 'react';
import { emitTo, listen } from '@tauri-apps/api/event';
import { getCurrentWindow } from '@tauri-apps/api/window';
import './AttentionPopup.css';

const HTTP_URL = import.meta.env.VITE_BACKEND_HTTP_URL || 'http://127.0.0.1:8000';

export interface AttentionPopupPayload {
  title: string;
  body: string;
  eventId?: string;
}

export function AttentionPopup() {
  const [alert, setAlert] = useState<AttentionPopupPayload | null>(null);
  const latestAlert = useRef<AttentionPopupPayload | null>(null);
  const [acknowledging, setAcknowledging] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let disposed = false;
    const listener = listen<AttentionPopupPayload>('show-attention-popup', ({ payload }) => {
      if (!disposed) {
        latestAlert.current = payload;
        setAlert(payload);
        setError('');
        setAcknowledging(false);
      }
    });
    const clearListener = listen('clear-attention-popup', () => {
      if (disposed) return;
      latestAlert.current = null;
      setAlert(null);
      setError('');
      setAcknowledging(false);
      void getCurrentWindow().hide().catch(console.error);
    });
    return () => {
      disposed = true;
      void listener.then(remove => remove()).catch(console.error);
      void clearListener.then(remove => remove()).catch(console.error);
    };
  }, []);

  useEffect(() => {
    if (!alert) return;
    const timeout = window.setTimeout(() => {
      if (latestAlert.current === alert) dismiss();
    }, 10000);
    return () => window.clearTimeout(timeout);
  }, [alert]);

  function dismiss() {
    latestAlert.current = null;
    setAlert(null);
    void getCurrentWindow().hide().catch(console.error);
  }

  async function acknowledge(current: AttentionPopupPayload) {
    if (!current.eventId) return;
    setAcknowledging(true);
    setError('');
    try {
      const response = await localFetch(`${HTTP_URL}/attention/events/${encodeURIComponent(current.eventId)}/acknowledge`, {
        method: 'POST',
      });
      if (!response.ok) throw new Error('Could not acknowledge the alert.');
      if (latestAlert.current === current) dismiss();
    } catch {
      if (latestAlert.current === current) setError('Could not clear this alert. Try again.');
    } finally {
      if (latestAlert.current === current) setAcknowledging(false);
    }
  }

  if (!alert) return null;
  return (
    <article className="attention-popup" aria-live="assertive">
      <header>
        <span>CallRizer</span>
        <button type="button" aria-label="Dismiss pop-up" onClick={dismiss}>×</button>
      </header>
      <strong>{alert.title}</strong>
      <p>{alert.body}</p>
      {error && <p role="status">{error}</p>}
      {alert.eventId && (
        <footer>
          <button type="button" disabled={acknowledging} onClick={() => void acknowledge(alert)}>Got it</button>
          <button type="button" onClick={() => {
            void emitTo('main', 'open-attention-event', alert.eventId)
              .then(() => { if (latestAlert.current === alert) dismiss(); })
              .catch(console.error);
          }}>Open alert</button>
        </footer>
      )}
    </article>
  );
}

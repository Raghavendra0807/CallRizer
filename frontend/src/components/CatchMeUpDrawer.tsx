import { useEffect, useState } from 'react';
import { localFetch } from '../services/localConnection';
import { CatchMeUpResponse } from '../types';
import { RefreshIcon, SparkIcon, XIcon } from './Icons';

interface CatchMeUpDrawerProps {
  httpUrl: string;
  isOpen: boolean;
  onClose: () => void;
  onNotify?: (message: string) => void;
}

export function CatchMeUpDrawer({ httpUrl, isOpen, onClose, onNotify }: CatchMeUpDrawerProps) {
  const [windowSeconds, setWindowSeconds] = useState<number>(180);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState<CatchMeUpResponse | null>(null);
  const [brief, setBrief] = useState('');
  const [briefSaved, setBriefSaved] = useState(false);
  const [showBrief, setShowBrief] = useState(false);

  const loadSummary = async (seconds: number) => {
    setLoading(true);
    try {
      const res = await localFetch(`${httpUrl}/ai/catch-me-up`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ window_seconds: seconds }),
      });
      if (res.ok) setData(await res.json());
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    void loadSummary(windowSeconds);
    void localFetch(`${httpUrl}/ai/brief`)
      .then((r) => (r.ok ? r.json() : null))
      .then((b) => {
        if (b && typeof b.brief === 'string') setBrief(b.brief);
      })
      .catch(() => {});
  }, [isOpen, httpUrl]);

  if (!isOpen) return null;

  const saveBrief = async () => {
    const res = await localFetch(`${httpUrl}/ai/brief`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ brief }),
    });
    if (res.ok) {
      setBriefSaved(true);
      onNotify?.('Meeting context saved for this call');
      window.setTimeout(() => setBriefSaved(false), 2000);
    }
  };

  return (
    <div className="card simulator-card" role="region" aria-label="Catch me up briefing">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><SparkIcon size={16} /></span>
          <div>
            <h3>Catch me up</h3>
            <p className="panel-subtitle">
              {data
                ? `${data.engine === 'llm' ? `${data.model} · ${Math.round(data.latency_ms)} ms` : 'Instant local summary'} · ${data.segment_count} utterances`
                : 'Summarizing recent conversation...'}
            </p>
          </div>
        </div>
        <div className="heading-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void loadSummary(windowSeconds)}
            disabled={loading}
          >
            <RefreshIcon size={13} /> Refresh
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} aria-label="Close catch me up">
            <XIcon size={14} /> Close
          </button>
        </div>
      </div>

      <div className="filter-pill-row" role="group" aria-label="Summary window">
        {[
          { label: 'Last 60s', value: 60 },
          { label: 'Last 3m', value: 180 },
          { label: 'Full call', value: 0 },
        ].map((opt) => (
          <button
            key={opt.value}
            type="button"
            className={`filter-pill ${windowSeconds === opt.value ? 'active' : ''}`}
            onClick={() => {
              setWindowSeconds(opt.value);
              void loadSummary(opt.value);
            }}
          >
            {opt.label}
          </button>
        ))}
        <button
          type="button"
          className={`filter-pill ${showBrief ? 'active' : ''}`}
          onClick={() => setShowBrief((v) => !v)}
        >
          {showBrief ? 'Hide call brief' : 'Add call brief'}
        </button>
      </div>

      {showBrief && (
        <div className="brief-editor">
          <label htmlFor="meeting-brief-textarea" className="helper-copy">
            Paste agenda, talking points, or doc snippets so Catch Me Up &amp; Draft Reply use your real context (cleared when session ends):
          </label>
          <textarea
            id="meeting-brief-textarea"
            name="meeting-brief-textarea"
            rows={3}
            value={brief}
            onChange={(e) => setBrief(e.target.value)}
            placeholder="e.g. Launch date shifted to Friday 10am. QA checklist owner is Jay. Budget cap is $12k."
          />
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void saveBrief()}>
              Save brief
            </button>
            {briefSaved && <span className="save-success-tag">Saved in RAM</span>}
          </div>
        </div>
      )}

      {loading && !data ? (
        <p className="helper-copy">Building briefing...</p>
      ) : data ? (
        <div className="catchup-body">
          <div className={`catchup-headline ${data.waiting_on_you ? 'is-waiting' : ''}`}>
            <strong>{data.headline}</strong>
            {data.suggested_focus && <span>{data.suggested_focus}</span>}
          </div>
          <ul className="catchup-bullets">
            {data.bullets.map((b, i) => (
              <li key={i}>{b}</li>
            ))}
          </ul>
          {data.fallback_reason && (
            <p className="helper-copy">Used local fallback: {data.fallback_reason}</p>
          )}
        </div>
      ) : null}
    </div>
  );
}

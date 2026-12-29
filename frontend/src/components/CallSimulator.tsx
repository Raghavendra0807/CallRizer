import { useEffect, useRef, useState } from 'react';
import { localFetch } from '../services/localConnection';
import { SimulationScenario, SimulationScenariosResponse } from '../types';
import { PlayIcon, StopIcon, XIcon } from './Icons';

interface CallSimulatorProps {
  httpUrl: string;
  isOpen: boolean;
  onClose: () => void;
  onLineSent?: (result: any) => void;
  onNotify?: (message: string) => void;
}

export function CallSimulator({ httpUrl, isOpen, onClose, onLineSent, onNotify }: CallSimulatorProps) {
  const [scenarios, setScenarios] = useState<SimulationScenario[]>([]);
  const [activeName, setActiveName] = useState('Jay');
  const [profileConfigured, setProfileConfigured] = useState(false);
  const [runningTitle, setRunningTitle] = useState<string | null>(null);
  const [progress, setProgress] = useState('');
  const [speakerRole, setSpeakerRole] = useState<'remote' | 'mic'>('remote');
  const [customSpeaker, setCustomSpeaker] = useState('Maya Chen');
  const [customText, setCustomText] = useState('');
  const [busy, setBusy] = useState(false);
  const abortRef = useRef(false);

  useEffect(() => {
    if (!isOpen) return;
    void localFetch(`${httpUrl}/intelligence/simulate/scenarios`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SimulationScenariosResponse | null) => {
        if (!data) return;
        setScenarios(data.scenarios);
        setActiveName(data.active_name);
        setProfileConfigured(data.profile_configured);
      })
      .catch(console.debug);
    return () => {
      abortRef.current = true;
    };
  }, [isOpen, httpUrl]);

  if (!isOpen) return null;

  const ensureDemoProfile = async () => {
    if (profileConfigured) return;
    await localFetch(`${httpUrl}/intelligence/user-profile`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        preferred_name: activeName,
        aliases: [],
        local_speaker_id: 'user',
      }),
    });
    setProfileConfigured(true);
    onNotify?.(`Demo name set to "${activeName}" (change anytime in Settings)`);
  };

  const runScenario = async (scenario: SimulationScenario) => {
    abortRef.current = false;
    setRunningTitle(scenario.title);
    setBusy(true);
    try {
      await ensureDemoProfile();
      for (let i = 0; i < scenario.lines.length; i++) {
        if (abortRef.current) break;
        const line = scenario.lines[i];
        setProgress(`Playing ${i + 1}/${scenario.lines.length} · ${line.speaker_name}: “${line.text.slice(0, 62)}${line.text.length > 62 ? '…' : ''}”`);
        const res = await localFetch(`${httpUrl}/intelligence/simulate/line`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(line),
        });
        if (res.ok) {
          onLineSent?.(await res.json());
        }
        if (i < scenario.lines.length - 1 && !abortRef.current) {
          await new Promise((resolve) => window.setTimeout(resolve, 650));
        }
      }
      if (!abortRef.current) {
        onNotify?.(`Finished "${scenario.title}" — check Alerts, Transcript, and Insights!`);
      }
    } finally {
      setRunningTitle(null);
      setProgress('');
      setBusy(false);
    }
  };

  const sendCustomLine = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = customText.trim();
    if (!text) return;
    setBusy(true);
    try {
      await ensureDemoProfile();
      const res = await localFetch(`${httpUrl}/intelligence/simulate/line`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          speaker_name: speakerRole === 'mic' ? 'You' : customSpeaker.trim() || 'Maya Chen',
          source: speakerRole === 'mic' ? 'microphone' : 'system_audio',
          text,
          duration: Math.max(1.5, Math.min(12, text.split(/\s+/).length * 0.45)),
        }),
      });
      if (res.ok) {
        const result = await res.json();
        setCustomText('');
        onLineSent?.(result);
        onNotify?.(
          result.attention_event?.requires_attention
            ? 'Direct alert triggered!'
            : result.answered_question
              ? 'Open question auto-resolved!'
              : 'Line processed by intelligence engine'
        );
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card simulator-card" role="region" aria-label="Live call simulator">
      <div className="card-header">
        <div>
          <h3>Live call simulator</h3>
          <p className="panel-subtitle">
            Test CallRizer&rsquo;s real alert, question, task, decision, and watchlist pipeline using &ldquo;{activeName}&rdquo;—no microphone or model download required.
          </p>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} aria-label="Close simulator">
          <XIcon size={14} /> Close
        </button>
      </div>

      {runningTitle && (
        <div className="simulator-status-bar" role="status">
          <span>
            <strong>{runningTitle}:</strong> {progress}
          </span>
          <button
            type="button"
            className="btn btn-danger btn-sm"
            onClick={() => {
              abortRef.current = true;
            }}
          >
            <StopIcon size={12} /> Stop
          </button>
        </div>
      )}

      <div className="simulator-scenarios">
        {scenarios.map((sc) => (
          <button
            key={sc.id}
            type="button"
            className="scenario-tile"
            disabled={busy}
            onClick={() => void runScenario(sc)}
          >
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px', color: '#c6f582', fontSize: '0.78rem', fontWeight: 600 }}>
              <PlayIcon size={12} /> Run scenario ({sc.lines.length} lines)
            </span>
            <strong>{sc.title}</strong>
            <span>{sc.description}</span>
          </button>
        ))}
      </div>

      <form className="simulator-composer" onSubmit={(e) => void sendCustomLine(e)}>
        <select
          id="sim-speaker-role"
          name="sim-speaker-role"
          aria-label="Simulated speaker source"
          value={speakerRole}
          onChange={(e) => setSpeakerRole(e.target.value === 'mic' ? 'mic' : 'remote')}
        >
          <option value="remote">Caller ({customSpeaker})</option>
          <option value="mic">You (mic reply)</option>
        </select>
        <input
          id="sim-line-text"
          name="sim-line-text"
          aria-label="Simulated spoken sentence"
          type="text"
          value={customText}
          onChange={(e) => setCustomText(e.target.value)}
          placeholder={
            speakerRole === 'mic'
              ? 'Simulate your reply to auto-resolve the latest question...'
              : `Try: "${activeName}, can you share the launch timeline?"`
          }
        />
        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !customText.trim()}>
          Send line
        </button>
      </form>

      {speakerRole === 'remote' && (
        <div className="inline-setting-field">
          <label htmlFor="sim-speaker-name" className="helper-copy">Caller name:</label>
          <input
            id="sim-speaker-name"
            name="sim-speaker-name"
            type="text"
            value={customSpeaker}
            onChange={(e) => setCustomSpeaker(e.target.value)}
            style={{ width: '180px', padding: '5px 9px', fontSize: '0.82rem' }}
          />
          <span className="helper-copy">Clear anytime with Stop listening / Clear session.</span>
        </div>
      )}
    </div>
  );
}

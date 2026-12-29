import { useCallback, useEffect, useState } from 'react';
import { localFetch } from '../services/localConnection';
import { AIConfigPublic } from '../types';
import { CheckIcon, SparkIcon, XIcon } from './Icons';

interface AISettingsCardProps {
  httpUrl: string;
  connected: boolean;
  onNotify?: (message: string) => void;
  onConfigUpdated?: (config: AIConfigPublic) => void;
}

export function AISettingsCard({ httpUrl, connected, onNotify, onConfigUpdated }: AISettingsCardProps) {
  const [config, setConfig] = useState<AIConfigPublic | null>(null);
  const [apiKeyDraft, setApiKeyDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  const loadConfig = useCallback(async () => {
    try {
      const res = await localFetch(`${httpUrl}/ai/config`);
      if (res.ok) {
        const data: AIConfigPublic = await res.json();
        setConfig(data);
        onConfigUpdated?.(data);
      }
    } catch {
      // Offline during initial boot
    }
  }, [httpUrl, onConfigUpdated]);

  useEffect(() => {
    if (connected) void loadConfig();
  }, [connected, loadConfig]);

  const patchConfig = async (payload: Record<string, unknown>, message?: string) => {
    setSaving(true);
    setTestResult(null);
    try {
      const res = await localFetch(`${httpUrl}/ai/config`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Could not save AI settings.');
      }
      const updated: AIConfigPublic = await res.json();
      setConfig(updated);
      onConfigUpdated?.(updated);
      if (message) onNotify?.(message);
    } catch (err) {
      setTestResult({ ok: false, message: err instanceof Error ? err.message : 'Save failed.' });
    } finally {
      setSaving(false);
    }
  };

  const handleSaveDetails = async () => {
    if (!config) return;
    const payload: Record<string, unknown> = {
      enabled: config.enabled,
      provider: config.provider,
      base_url: config.base_url,
      model: config.model,
      transcription_model: config.transcription_model,
      reasoning_effort: config.reasoning_effort,
      enable_catch_me_up: config.enable_catch_me_up,
      enable_reply_coach: config.enable_reply_coach,
      enable_executive_recap: config.enable_executive_recap,
      enable_alert_refinement: config.enable_alert_refinement,
      enable_cloud_transcription: config.enable_cloud_transcription,
    };
    if (apiKeyDraft.trim()) payload.api_key = apiKeyDraft.trim();
    await patchConfig(payload, 'AI Copilot settings saved');
    setApiKeyDraft('');
  };

  const handleTest = async () => {
    setTesting(true);
    setTestResult(null);
    try {
      if (apiKeyDraft.trim()) {
        await patchConfig({ api_key: apiKeyDraft.trim() });
        setApiKeyDraft('');
      }
      const res = await localFetch(`${httpUrl}/ai/test`, { method: 'POST' });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Connection test failed.');
      setTestResult({
        ok: true,
        message: `Connected to ${data.model} in ${Math.round(data.latency_ms)} ms`,
      });
      void loadConfig();
    } catch (err) {
      setTestResult({
        ok: false,
        message: err instanceof Error ? err.message : 'Could not reach AI provider.',
      });
    } finally {
      setTesting(false);
    }
  };

  if (!config) {
    return (
      <div className="card device-settings">
        <div className="card-header">
          <div className="card-title-group">
            <span className="card-icon"><SparkIcon size={17} /></span>
            <div>
              <h3>AI copilot (Groq · GPT-OSS 120B)</h3>
              <span className="card-subtitle">Connect to the local service to configure optional API acceleration.</span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="card device-settings ai-settings-card">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><SparkIcon size={17} /></span>
          <div>
            <h3>AI copilot (Groq · GPT-OSS 120B)</h3>
            <span className="card-subtitle">
              Optional bring-your-own-key API for Catch Me Up, spoken reply coaching, executive recaps, and fast cloud audio transcription.
            </span>
          </div>
        </div>
        <span className={`phase-pill ${config.enabled ? 'ai-pill-on' : ''}`}>
          {config.enabled ? `On · ${config.model}` : 'Off (local only)'}
        </span>
      </div>

      <label className="pref-toggle-label" htmlFor="ai-master-toggle">
        <input
          id="ai-master-toggle"
          name="ai-master-toggle"
          type="checkbox"
          checked={config.enabled}
          disabled={!connected || saving}
          onChange={(e) => {
            const next = e.target.checked;
            setConfig({ ...config, enabled: next });
            void patchConfig({ enabled: next }, next ? 'AI Copilot enabled' : 'Switched to local-only mode');
          }}
        />
        <span>
          <strong>Enable optional AI API</strong> — off by default; transcript snippets are sent only to your chosen endpoint when enabled.
        </span>
      </label>

      <div className="ai-preset-row" role="group" aria-label="AI provider presets">
        {config.presets.map((preset) => (
          <button
            key={preset.id}
            type="button"
            className={`filter-pill ${config.provider === preset.id ? 'active' : ''}`}
            onClick={() => {
              setConfig({
                ...config,
                provider: preset.id,
                base_url: preset.base_url || config.base_url,
                model: preset.model || config.model,
                transcription_model: preset.transcription_model,
              });
              setTestResult(null);
            }}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <form className="ai-form-grid" onSubmit={(e) => { e.preventDefault(); void handleSaveDetails(); }}>
        <div className="identity-form-group">
          <label htmlFor="ai-api-key">API key {config.using_env_key ? '(from environment)' : config.has_api_key ? `(saved: ${config.api_key_hint})` : ''}</label>
          <div className="quick-add-row">
            <input
              id="ai-api-key"
              name="ai-api-key"
              type="password"
              autoComplete="off"
              value={apiKeyDraft}
              onChange={(e) => setApiKeyDraft(e.target.value)}
              placeholder={config.has_api_key ? 'Enter a new key to replace...' : 'Paste gsk_... (free at console.groq.com)'}
            />
            {config.has_api_key && !config.using_env_key && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => void patchConfig({ clear_api_key: true }, 'API key removed')}
              >
                <XIcon size={13} /> Clear
              </button>
            )}
          </div>
          <span className="helper-copy">Stored locally only in preferences.json and never sent back in plaintext. Ollama needs no key.</span>
        </div>

        <div className="identity-form-group">
          <label htmlFor="ai-model-name">Model ID</label>
          <input
            id="ai-model-name"
            name="ai-model-name"
            type="text"
            value={config.model}
            onChange={(e) => setConfig({ ...config, model: e.target.value })}
            placeholder="openai/gpt-oss-120b"
          />
        </div>

        <div className="identity-form-group">
          <label htmlFor="ai-base-url">OpenAI-compatible base URL</label>
          <input
            id="ai-base-url"
            name="ai-base-url"
            type="text"
            value={config.base_url}
            onChange={(e) => setConfig({ ...config, base_url: e.target.value })}
            placeholder="https://api.groq.com/openai/v1"
          />
        </div>

        <div className="identity-form-group">
          <label htmlFor="ai-reasoning-effort">GPT-OSS reasoning speed</label>
          <select
            id="ai-reasoning-effort"
            name="ai-reasoning-effort"
            value={config.reasoning_effort}
            onChange={(e) =>
              setConfig({ ...config, reasoning_effort: e.target.value as 'low' | 'medium' | 'high' })
            }
          >
            <option value="low">Low (fastest for live calls)</option>
            <option value="medium">Medium (balanced)</option>
            <option value="high">High (deepest summaries)</option>
          </select>
        </div>

        <div className="identity-form-group">
          <label htmlFor="ai-transcription-model">Audio transcription model</label>
          <input
            id="ai-transcription-model"
            name="ai-transcription-model"
            type="text"
            value={config.transcription_model}
            onChange={(e) => setConfig({ ...config, transcription_model: e.target.value })}
            placeholder="whisper-large-v3-turbo"
          />
        </div>
      </form>

      <div className="ai-feature-toggles">
        <label className="pref-toggle-label" htmlFor="ai-feat-catch">
          <input
            id="ai-feat-catch"
            name="ai-feat-catch"
            type="checkbox"
            checked={config.enable_catch_me_up}
            onChange={(e) => setConfig({ ...config, enable_catch_me_up: e.target.checked })}
          />
          <span>Catch me up summaries</span>
        </label>
        <label className="pref-toggle-label" htmlFor="ai-feat-reply">
          <input
            id="ai-feat-reply"
            name="ai-feat-reply"
            type="checkbox"
            checked={config.enable_reply_coach}
            onChange={(e) => setConfig({ ...config, enable_reply_coach: e.target.checked })}
          />
          <span>Draft spoken reply coach</span>
        </label>
        <label className="pref-toggle-label" htmlFor="ai-feat-recap">
          <input
            id="ai-feat-recap"
            name="ai-feat-recap"
            type="checkbox"
            checked={config.enable_executive_recap}
            onChange={(e) => setConfig({ ...config, enable_executive_recap: e.target.checked })}
          />
          <span>Executive recap, Slack &amp; email drafts</span>
        </label>
        <label className="pref-toggle-label" htmlFor="ai-feat-stt">
          <input
            id="ai-feat-stt"
            name="ai-feat-stt"
            type="checkbox"
            checked={config.enable_cloud_transcription}
            onChange={(e) => setConfig({ ...config, enable_cloud_transcription: e.target.checked })}
          />
          <span>Analyze uploaded recordings via Whisper API</span>
        </label>
      </div>

      {testResult && (
        <div
          role="status"
          className={`ai-test-banner ${testResult.ok ? 'is-ok' : 'is-err'}`}
        >
          {testResult.ok ? <CheckIcon size={14} /> : <XIcon size={14} />}
          <span>{testResult.message}</span>
        </div>
      )}

      <div className="heading-actions">
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={!connected || saving}
          onClick={() => void handleSaveDetails()}
        >
          {saving ? 'Saving...' : 'Save AI settings'}
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={!connected || testing}
          onClick={() => void handleTest()}
        >
          {testing ? 'Testing...' : 'Test connection'}
        </button>
        {config.total_requests > 0 && (
          <span className="helper-copy">
            {config.total_requests} request{config.total_requests === 1 ? '' : 's'} · avg {Math.round(config.avg_latency_ms)} ms
          </span>
        )}
      </div>

      <div className="card-footer">
        <span>Zero-dependency OpenAI-compatible client · Works with Groq, OpenAI, OpenRouter &amp; Ollama</span>
        <span>Gracefully falls back to instant local mode if offline</span>
      </div>
    </div>
  );
}

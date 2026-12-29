import { localFetch } from '../services/localConnection';
import { useState, useEffect } from 'react';
import { HealthResponse, BackendStatusInfo } from '../types';

interface HealthCardProps {
  httpUrl: string;
  supervisorInfo?: BackendStatusInfo;
  onRestartBackend?: () => Promise<void>;
  active?: boolean;
}

export function HealthCard({ httpUrl, supervisorInfo, onRestartBackend, active = true }: HealthCardProps) {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [lastChecked, setLastChecked] = useState<string>('');
  const [restarting, setRestarting] = useState<boolean>(false);

  const fetchHealth = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await localFetch(`${httpUrl}/health`);
      if (!res.ok) {
        throw new Error(`HTTP error ${res.status}: ${res.statusText}`);
      }
      const data: HealthResponse = await res.json();
      setHealth(data);
      setLastChecked(new Date().toLocaleTimeString());
    } catch (err: any) {
      setError(err?.message || 'Failed to fetch backend health status');
      setHealth(null);
    } finally {
      setLoading(false);
    }
  };

  const handleRestart = async () => {
    if (!onRestartBackend) return;
    setRestarting(true);
    try {
      await onRestartBackend();
      setTimeout(fetchHealth, 1500);
    } finally {
      setRestarting(false);
    }
  };

  useEffect(() => {
    if (!active) return;
    void fetchHealth();
    const interval = setInterval(() => void fetchHealth(), 15000);
    return () => clearInterval(interval);
  }, [httpUrl, active]);

  return (
    <div className="card health-card">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon">⚡</span>
          <h3>Backend Health & Process Supervisor</h3>
        </div>
        <div style={{ display: 'flex', gap: '8px' }}>
          {onRestartBackend && (
            <button
              className="btn-icon"
              onClick={handleRestart}
              disabled={restarting}
              title="Restart backend process"
            >
              {restarting ? 'Restarting...' : 'Restart'}
            </button>
          )}
          <button
            className="btn-icon"
            onClick={fetchHealth}
            disabled={loading}
            title="Refresh health status"
          >
            {loading ? '⟳...' : '⟳ Refresh'}
          </button>
        </div>
      </div>

      <div className="card-body">
        {supervisorInfo && supervisorInfo.status !== 'ready' && (
          <div
            className={`status-banner ${
              supervisorInfo.status === 'failed' ? 'banner-error' : 'banner-warning'
            }`}
            style={{ marginBottom: '14px' }}
          >
            <span className="banner-icon">
              {supervisorInfo.status === 'failed' ? '❌' : '⏳'}
            </span>
            <div className="banner-text">
              <strong>Process Supervisor: {supervisorInfo.status.toUpperCase()}</strong>
              <p>
                {supervisorInfo.error ||
                  (supervisorInfo.status === 'starting'
                    ? 'Launching packaged backend process...'
                    : 'Process is currently stopped or stopping.')}
              </p>
            </div>
          </div>
        )}

        {error ? (
          <div className="status-banner banner-error">
            <span className="banner-icon">⚠️</span>
            <div className="banner-text">
              <strong>Offline or unreachable</strong>
              <p>{error}</p>
            </div>
          </div>
        ) : health ? (
          <div className="metrics-grid">
            <div className="metric-item">
              <span className="metric-label">Service</span>
              <span className="metric-value">{health.app}</span>
            </div>
            <div className="metric-item">
              <span className="metric-label">Status</span>
              <span className="metric-value metric-accent">{health.status.toUpperCase()}</span>
            </div>
            <div className="metric-item">
              <span className="metric-label">Supervisor</span>
              <span className="metric-value">
                {supervisorInfo
                  ? supervisorInfo.managed
                    ? `Managed (PID ${supervisorInfo.pid ?? '—'})`
                    : 'Dev / External'
                  : 'Active'}
              </span>
            </div>
            <div className="metric-item">
              <span className="metric-label">Environment</span>
              <span className="metric-value">{health.environment}</span>
            </div>
            <div className="metric-item">
              <span className="metric-label">Uptime</span>
              <span className="metric-value">{health.uptime_seconds}s</span>
            </div>
            <div className="metric-item">
              <span className="metric-label">Active Sockets</span>
              <span className="metric-value">{health.active_websockets}</span>
            </div>
          </div>
        ) : (
          <p className="loading-text">Connecting to Callrizer backend...</p>
        )}
      </div>

      <div className="card-footer">
        <span className="footer-note">Endpoint: <code>{httpUrl}/health</code></span>
        {lastChecked && <span className="footer-time">Checked: {lastChecked}</span>}
      </div>
    </div>
  );
}

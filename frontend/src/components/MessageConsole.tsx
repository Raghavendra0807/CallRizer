import { useState, FormEvent } from 'react';
import { ConnectionState, LogEntry, WebSocketMessage } from '../types';
import { CpuIcon } from './Icons';

interface MessageConsoleProps {
  status: ConnectionState;
  logs: LogEntry[];
  onSendMessage: (msg: WebSocketMessage) => boolean;
  onSendPing: () => boolean;
  onClearLogs: () => void;
  onReconnect: () => void;
  wsUrl: string;
}

export function MessageConsole({
  status,
  logs,
  onSendMessage,
  onSendPing,
  onClearLogs,
  onReconnect,
  wsUrl,
}: MessageConsoleProps) {
  const [echoText, setEchoText] = useState('');

  const handleEchoSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!echoText.trim()) return;
    onSendMessage({
      type: 'echo',
      payload: { message: echoText.trim() },
    });
    setEchoText('');
  };

  const handleStatusRequest = () => {
    onSendMessage({
      type: 'status_request',
      payload: {},
    });
  };

  return (
    <div className="card console-card">
      <div className="card-header">
        <div className="card-title-group">
          <span className="card-icon"><CpuIcon size={17} /></span>
          <h3>WebSocket diagnostics</h3>
        </div>
        <div className="card-actions">
          {status !== 'connected' && (
            <button className="btn-secondary" onClick={onReconnect}>
              Reconnect
            </button>
          )}
          <button className="btn-ghost" onClick={onClearLogs} title="Clear log output">
            Clear
          </button>
        </div>
      </div>

      <div className="console-controls">
        <button
          className="btn-primary"
          onClick={onSendPing}
          disabled={status !== 'connected'}
        >
          Send Ping
        </button>
        <button
          className="btn-secondary"
          onClick={handleStatusRequest}
          disabled={status !== 'connected'}
        >
          Query Status
        </button>

        <form onSubmit={handleEchoSubmit} className="echo-form">
          <input
            id="ws-echo-input"
            name="ws-echo-input"
            aria-label="Echo message payload"
            type="text"
            className="input-text"
            placeholder="Type message to echo..."
            value={echoText}
            onChange={(e) => setEchoText(e.target.value)}
            disabled={status !== 'connected'}
          />
          <button
            type="submit"
            className="btn btn-secondary"
            disabled={status !== 'connected' || !echoText.trim()}
          >
            Send echo
          </button>
        </form>
      </div>

      <div className="log-viewer">
        <div className="log-header">
          <span>Direction & Type</span>
          <span>Time</span>
        </div>
        <div className="log-body">
          {logs.length === 0 ? (
            <div className="log-empty">
              <span>No WebSocket messages yet. Actions and events will stream here.</span>
            </div>
          ) : (
            logs.map((log) => (
              <div key={log.id} className={`log-row log-${log.direction}`}>
                <div className="log-row-main">
                  <span className={`badge-direction badge-${log.direction}`}>
                    {log.direction === 'in' ? 'IN' : log.direction === 'out' ? 'OUT' : 'SYS'}
                  </span>
                  <strong className="log-type">{log.type}</strong>
                  {log.details && (
                    <span className="log-details">
                      {typeof log.details === 'object'
                        ? JSON.stringify(log.details)
                        : String(log.details)}
                    </span>
                  )}
                </div>
                <span className="log-time">{log.timestamp}</span>
              </div>
            ))
          )}
        </div>
      </div>

      <div className="card-footer">
        <span className="footer-note">WebSocket URI: <code>{wsUrl}</code></span>
        <span className="footer-count">{logs.length} events logged</span>
      </div>
    </div>
  );
};

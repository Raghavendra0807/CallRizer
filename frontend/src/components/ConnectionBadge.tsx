import { ConnectionState, BackendSupervisorStatus } from '../types';

interface ConnectionBadgeProps {
  status: ConnectionState;
  latency: number | null;
  backendStatus?: BackendSupervisorStatus;
}

export function ConnectionBadge({ status, latency, backendStatus }: ConnectionBadgeProps) {
  const getStatusConfig = () => {
    // 1. Process Supervisor state overrides when backend is starting or failed
    if (backendStatus === 'starting') {
      return {
        label: 'Backend Starting...',
        className: 'badge-connecting',
        dotClass: 'dot-pulse-yellow',
      };
    }
    if (backendStatus === 'failed') {
      return {
        label: 'Backend Failed',
        className: 'badge-error',
        dotClass: 'dot-pulse-red',
      };
    }
    if (backendStatus === 'stopping') {
      return {
        label: 'Backend Stopping...',
        className: 'badge-disconnected',
        dotClass: 'dot-static-gray',
      };
    }

    // 2. Gateway WebSocket connection state
    switch (status) {
      case 'connected':
        return {
          label: 'Connected',
          className: 'badge-connected',
          dotClass: 'dot-pulse-green',
        };
      case 'connecting':
        return {
          label: 'Connecting...',
          className: 'badge-connecting',
          dotClass: 'dot-pulse-yellow',
        };
      case 'error':
        return {
          label: 'Connection Error',
          className: 'badge-error',
          dotClass: 'dot-pulse-red',
        };
      case 'disconnected':
      default:
        return {
          label: 'Disconnected',
          className: 'badge-disconnected',
          dotClass: 'dot-static-gray',
        };
    }
  };

  const config = getStatusConfig();

  return (
    <div className={`connection-badge ${config.className}`}>
      <span className={`status-dot ${config.dotClass}`} />
      <span className="badge-label">{config.label}</span>
      {status === 'connected' && latency !== null && backendStatus !== 'starting' && (
        <span className="badge-latency">{latency}ms</span>
      )}
    </div>
  );
}

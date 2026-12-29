import { useState, useEffect, useRef, useCallback } from 'react';
import { ConnectionState, WebSocketMessage, LogEntry } from '../types';
import { localWebSocket } from '../services/localConnection';

const DEFAULT_WS_URL = import.meta.env.VITE_BACKEND_WS_URL || 'ws://127.0.0.1:8000/ws';

export function useWebSocket(url: string = DEFAULT_WS_URL) {
  const [status, setStatus] = useState<ConnectionState>('disconnected');
  const [latency, setLatency] = useState<number | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const openingRef = useRef<symbol | null>(null);
  const reconnectTimeoutRef = useRef<number | null>(null);
  const pingTimestampRef = useRef<number | null>(null);
  const isManuallyClosedRef = useRef(false);
  const listenersRef = useRef<Set<(msg: WebSocketMessage) => void>>(new Set());

  const subscribe = useCallback((listener: (msg: WebSocketMessage) => void) => {
    listenersRef.current.add(listener);
    return () => {
      listenersRef.current.delete(listener);
    };
  }, []);

  const addLog = useCallback((direction: 'in' | 'out' | 'sys', type: string, details?: any) => {
    const entry: LogEntry = {
      id: Math.random().toString(36).substring(2, 9),
      timestamp: new Date().toLocaleTimeString(),
      direction,
      type,
      details,
    };
    setLogs((prev) => [entry, ...prev.slice(0, 49)]); // Keep last 50 logs
  }, []);

  const disposedRef = useRef(false);

  const connect = useCallback(async () => {
    if (
      disposedRef.current ||
      openingRef.current ||
      (wsRef.current &&
        (wsRef.current.readyState === WebSocket.OPEN ||
          wsRef.current.readyState === WebSocket.CONNECTING))
    ) {
      return;
    }

    isManuallyClosedRef.current = false;
    setStatus('connecting');
    addLog('sys', 'Connecting', `Attempting connection to ${url}`);
    const opening = Symbol();
    openingRef.current = opening;

    try {
      const socket = await localWebSocket(url);
      if (disposedRef.current || openingRef.current !== opening) {
        if (socket.readyState === WebSocket.OPEN) {
          socket.close();
        } else if (socket.readyState === WebSocket.CONNECTING) {
          socket.onopen = () => socket.close();
        }
        return;
      }
      openingRef.current = null;
      wsRef.current = socket;

      socket.onopen = () => {
        if (wsRef.current !== socket) return;
        setStatus('connected');
        addLog('sys', 'Connected', 'WebSocket connection established');
      };

      socket.onmessage = (event) => {
        if (wsRef.current !== socket) return;
        try {
          const parsed: WebSocketMessage = JSON.parse(event.data);
          
          if (parsed.type === 'pong' && pingTimestampRef.current) {
            const rtt = Math.round(performance.now() - pingTimestampRef.current);
            setLatency(rtt);
            pingTimestampRef.current = null;
          }

          // Notify registered message subscribers
          listenersRef.current.forEach((listener) => {
            try {
              listener(parsed);
            } catch (err) {
              console.error('WebSocket subscriber error:', err);
            }
          });

          addLog('in', parsed.type);
        } catch {
          addLog('in', 'Invalid message');
        }
      };

      socket.onerror = (err) => {
        if (wsRef.current !== socket) return;
        setStatus('error');
        addLog('sys', 'Error', 'WebSocket encountered an error');
        console.error('WebSocket Error:', err);
      };

      socket.onclose = () => {
        if (wsRef.current !== socket) return;
        setStatus('disconnected');
        setLatency(null);
        addLog('sys', 'Disconnected', 'WebSocket connection closed');
        wsRef.current = null;

        // Auto-reconnect after 3 seconds if not intentionally closed
        if (!isManuallyClosedRef.current) {
          reconnectTimeoutRef.current = window.setTimeout(() => {
            addLog('sys', 'Reconnecting', 'Scheduling reconnection attempt...');
            connect();
          }, 3000);
        }
      };
    } catch (err: any) {
      if (openingRef.current !== opening) return;
      openingRef.current = null;
      setStatus('error');
      addLog('sys', 'Connection Failed', err?.message || 'Unknown error');
      reconnectTimeoutRef.current = window.setTimeout(() => void connect(), 3000);
    }
  }, [url, addLog]);

  const disconnect = useCallback(() => {
    isManuallyClosedRef.current = true;
    openingRef.current = null;
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current);
      reconnectTimeoutRef.current = null;
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setStatus('disconnected');
    setLatency(null);
  }, []);

  const sendMessage = useCallback((message: WebSocketMessage) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
      addLog('sys', 'Send Failed', 'Cannot send message: WebSocket is not connected');
      return false;
    }

    if (message.type === 'ping') {
      pingTimestampRef.current = performance.now();
    }

    try {
      wsRef.current.send(JSON.stringify(message));
      addLog('out', message.type);
      return true;
    } catch (err: any) {
      addLog('sys', 'Send Error', err?.message || 'Error serializing message');
      return false;
    }
  }, [addLog]);

  const sendPing = useCallback(() => {
    return sendMessage({
      type: 'ping',
      payload: { timestamp: Date.now() },
    });
  }, [sendMessage]);

  const clearLogs = useCallback(() => {
    setLogs([]);
  }, []);

  useEffect(() => {
    disposedRef.current = false;
    // Defer initial dial by one microtask/tick so React StrictMode probe unmount
    // cancels cleanly without triggering a spurious browser WS warning.
    const startTimer = window.setTimeout(() => {
      if (!disposedRef.current) void connect();
    }, 0);

    return () => {
      window.clearTimeout(startTimer);
      disposedRef.current = true;
      isManuallyClosedRef.current = true;
      openingRef.current = null;
      if (reconnectTimeoutRef.current) {
        clearTimeout(reconnectTimeoutRef.current);
      }
      if (wsRef.current) {
        const sock = wsRef.current;
        wsRef.current = null;
        if (sock.readyState === WebSocket.OPEN) {
          sock.close();
        } else if (sock.readyState === WebSocket.CONNECTING) {
          sock.onopen = () => sock.close();
        }
      }
    };
  }, [connect]);

  return {
    status,
    latency,
    logs,
    connect,
    disconnect,
    sendMessage,
    sendPing,
    clearLogs,
    subscribe,
    url,
  };
}

import { localFetch } from '../services/localConnection';
import { useState, useEffect, useCallback } from 'react';
import { isTauri, invoke } from '@tauri-apps/api/core';
import { listen, UnlistenFn } from '@tauri-apps/api/event';
import type { BackendStatusInfo } from '../types';

const HTTP_URL = import.meta.env.VITE_BACKEND_HTTP_URL || 'http://127.0.0.1:8000';

export function useBackendSupervisor() {
  const [statusInfo, setStatusInfo] = useState<BackendStatusInfo>({
    status: 'starting',
    host: '127.0.0.1',
    port: 8000,
    pid: null,
    managed: false,
    error: null,
    uptime_seconds: null,
  });

  const [loading, setLoading] = useState(true);

  // Restart backend via Tauri IPC command
  const restartBackend = useCallback(async () => {
    if (isTauri()) {
      try {
        const info = await invoke<BackendStatusInfo>('restart_backend');
        setStatusInfo(info);
      } catch (err: any) {
        console.error('Failed to restart backend:', err);
        setStatusInfo((prev) => ({
          ...prev,
          status: 'failed',
          error: String(err),
        }));
      }
    }
  }, []);

  // Stop backend via Tauri IPC command
  const stopBackend = useCallback(async () => {
    if (isTauri()) {
      try {
        const info = await invoke<BackendStatusInfo>('stop_backend');
        setStatusInfo(info);
      } catch (err: any) {
        console.error('Failed to stop backend:', err);
      }
    }
  }, []);

  useEffect(() => {
    let unlisten: UnlistenFn | null = null;
    let pollInterval: number | null = null;
    let isMounted = true;

    async function initSupervisor() {
      if (isTauri()) {
        try {
          // 1. Initial status query
          const initial = await invoke<BackendStatusInfo>('get_backend_status');
          if (isMounted) {
            setStatusInfo(initial);
            setLoading(false);
          }

          // 2. Listen to live status change events from Rust supervisor
          unlisten = await listen<BackendStatusInfo>('backend-status-changed', (event) => {
            if (isMounted) {
              setStatusInfo(event.payload);
            }
          });
        } catch (err: any) {
          console.warn('Tauri backend supervisor command failed, falling back to HTTP health polling:', err);
          setupBrowserPolling();
        }
      } else {
        setupBrowserPolling();
      }
    }

    // Fallback for standalone browser development
    function setupBrowserPolling() {
      const checkHealth = async () => {
        try {
          const res = await localFetch(`${HTTP_URL}/health`);
          if (res.ok) {
            const data = await res.json();
            if (isMounted) {
              setStatusInfo({
                status: 'ready',
                host: '127.0.0.1',
                port: 8000,
                pid: null,
                managed: false,
                error: null,
                uptime_seconds: data.uptime_seconds ?? null,
              });
              setLoading(false);
            }
          } else {
            if (isMounted) {
              setStatusInfo((prev) => ({
                ...prev,
                status: 'starting',
                error: `HTTP ${res.status}: ${res.statusText}`,
              }));
            }
          }
        } catch {
          if (isMounted) {
            setStatusInfo((prev) => ({
              ...prev,
              status: 'starting',
              error: 'Backend is offline or starting...',
            }));
          }
        }
      };

      checkHealth();
      pollInterval = window.setInterval(checkHealth, 2000);
    }

    initSupervisor();

    return () => {
      isMounted = false;
      if (unlisten) unlisten();
      if (pollInterval) clearInterval(pollInterval);
    };
  }, []);

  return {
    statusInfo,
    backendStatus: statusInfo.status,
    isReady: statusInfo.status === 'ready',
    error: statusInfo.error,
    loading,
    restartBackend,
    stopBackend,
  };
}

import { invoke, isTauri } from '@tauri-apps/api/core';

async function localToken() {
  return isTauri() ? invoke<string | null>('get_local_token') : null;
}

function localUrl(value: string, scheme: 'http:' | 'ws:') {
  const url = new URL(value);
  if (url.protocol !== scheme || !['127.0.0.1', 'localhost'].includes(url.hostname) ||
      url.username || url.password || (isTauri() && url.origin !== `${scheme}//127.0.0.1:8000`)) {
    throw new Error('CallRizer requires a local backend address.');
  }
  return url;
}

export async function localFetch(value: string, init: RequestInit = {}) {
  const url = localUrl(value, 'http:');
  const headers = new Headers(init.headers);
  if (url.pathname !== '/health') {
    const token = await localToken();
    if (token) headers.set('Authorization', `Bearer ${token}`);
  }
  return fetch(url, { ...init, headers, cache: 'no-store', credentials: 'omit', redirect: 'error' });
}

export async function localWebSocket(value: string) {
  const url = localUrl(value, 'ws:');
  const token = await localToken();
  return new WebSocket(url, token ? ['callrizer', token] : []);
}

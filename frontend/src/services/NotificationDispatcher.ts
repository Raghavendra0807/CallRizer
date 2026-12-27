import { localFetch } from './localConnection';
import { invoke, isTauri } from '@tauri-apps/api/core';
import { emitTo } from '@tauri-apps/api/event';
import { isPermissionGranted, onAction, requestPermission } from '@tauri-apps/plugin-notification';
import { AttentionEvent, AttentionPreferences } from '../types';
import type { AttentionPopupPayload } from '../components/AttentionPopup';

async function showDesktopPopup(payload: AttentionPopupPayload, isCurrent = () => true) {
  if (!isCurrent()) return;
  await emitTo('attention-popup', 'show-attention-popup', payload);
  if (isCurrent()) await invoke('show_attention_popup');
}

export type NavigationTarget = {
  type: 'attention' | 'task' | 'question';
  id: string;
};

export class NotificationDispatcher {
  private dispatchedEventIds = new Set<string>();
  private nativeTargets = new Map<number, string>();
  private listener?: Awaited<ReturnType<typeof onAction>>;
  private initializing?: Promise<boolean>;
  private disposed = false;
  private conversationVersion = 0;

  constructor(private httpUrl: string, private onNavigateCallback?: (target: NavigationTarget) => void) {}

  public setNavigateCallback(cb: (target: NavigationTarget) => void) {
    this.onNavigateCallback = cb;
  }

  public setHttpUrl(url: string) {
    this.httpUrl = url;
  }

  public async previewDesktopAlert() {
    await showDesktopPopup({
      title: 'Test alert',
      body: 'Maya asked: Can you share your screen?',
    });
  }

  public dispose() {
    this.disposed = true;
    void this.listener?.unregister().catch(console.debug);
  }

  public clearConversation() {
    this.conversationVersion += 1;
    this.dispatchedEventIds.clear();
    this.nativeTargets.clear();
    if (isTauri()) void emitTo('attention-popup', 'clear-attention-popup').catch(console.debug);
  }

  /** Call from a user gesture so browsers can display their permission prompt. */
  public init(): Promise<boolean> {
    this.initializing ??= this.checkPermission().catch(() => false).finally(() => {
      this.initializing = undefined;
    });
    return this.initializing;
  }

  private async checkPermission(): Promise<boolean> {
    if (!isTauri()) {
      if (!('Notification' in window)) return false;
      const permission = Notification.permission === 'default'
        ? await Notification.requestPermission() : Notification.permission;
      return permission === 'granted';
    }

    const granted = await isPermissionGranted() || (await requestPermission()) === 'granted';
    if (granted && !this.disposed && !this.listener) {
      try {
        const listener = await onAction(({ actionId, notification }) => {
          if (actionId !== 'tap' && actionId !== 'open') return;
          const id = notification && this.nativeTargets.get(notification.id);
          if (id) this.onNavigateCallback?.({ type: 'attention', id });
        });
        if (this.disposed) await listener.unregister();
        else this.listener = listener;
      } catch (error) {
        console.debug('Notification click actions unavailable', error);
      }
    }
    return granted;
  }

  public async dispatch(event: AttentionEvent, prefs: AttentionPreferences): Promise<boolean> {
    const id = event.attention_event_id;
    if (this.disposed || this.dispatchedEventIds.has(id) || event.acknowledged ||
      event.notification_recommendation !== 'immediate' ||
      !['pending', 'recommended', 'failed'].includes(event.notification_status) ||
      !prefs.enable_native_notifications ||
      (prefs.quiet_mode && !(event.priority === 'critical' && prefs.quiet_mode_override_critical))) {
      return false;
    }

    this.dispatchedEventIds.add(id);
    const version = this.conversationVersion;
    const isCurrent = () => !this.disposed && version === this.conversationVersion;
    const nativeId = this.hashString(id);
    try {
      const speaker = event.speaker_name?.trim() || 'A caller';
      const detailTitle = event.event_type === 'direct_question' ? `${speaker} asked you a question`
        : event.event_type === 'direct_address' ? `${speaker} is speaking to you` : event.title;
      const title = prefs.show_popup_details ? detailTitle : 'CallRizer alert';
      const body = prefs.show_popup_details ? event.spoken_text || event.description : 'Open CallRizer to view the request.';
      if (isTauri()) {
        try {
          await showDesktopPopup({ title, body, eventId: id }, isCurrent);
        } catch {
          if (!(await this.init())) throw new Error('Desktop notification permission is unavailable.');
          if (!isCurrent()) return false;
          this.nativeTargets.set(nativeId, id);
          await invoke('plugin:notification|notify', { options: { id: nativeId, title: 'CallRizer alert', body: 'Open CallRizer to view the request.' } });
        }
      } else {
        const permitted = await (this.initializing ?? ('Notification' in window && Notification.permission === 'granted'));
        if (!isCurrent()) return false;
        if (!permitted) throw new Error('Desktop notification permission is unavailable.');
        const notice = new Notification('CallRizer alert', { body: 'Open CallRizer to view the request.', tag: id });
        notice.onclick = () => {
          window.focus();
          this.onNavigateCallback?.({ type: 'attention', id });
          notice.close();
        };
      }
      if (!isCurrent()) return false;
      if (prefs.notification_sound) this.playChime(event.priority === 'critical');
      await this.report(id, 'notification-delivered', { native_notification_id: nativeId });
      return true;
    } catch (error) {
      this.dispatchedEventIds.delete(id);
      this.nativeTargets.delete(nativeId);
      await this.report(id, 'notification-failed', { error: String(error) });
      return false;
    }
  }

  private async report(id: string, endpoint: string, body: object) {
    try {
      const response = await localFetch(`${this.httpUrl}/attention/events/${encodeURIComponent(id)}/${endpoint}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (!response.ok) console.debug('Alert delivery report rejected', response.status);
    } catch (error) {
      console.debug('Alert delivery report unavailable', error);
    }
  }

  private playChime(isCritical: boolean) {
    try {
      const ctx = new AudioContext();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.value = isCritical ? 880 : 587;
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.onended = () => { void ctx.close().catch(console.debug); };
      osc.start();
      osc.stop(ctx.currentTime + 0.35);
    } catch {
      // Audio may be unavailable on machines without a playback device.
    }
  }

  private hashString(str: string): number {
    let hash = 0;
    for (let i = 0; i < str.length; i++) hash = (31 * hash + str.charCodeAt(i)) | 0;
    return hash & 0x7fffffff;
  }
}

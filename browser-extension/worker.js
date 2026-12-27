let queue = Promise.resolve();
const offscreenUrl = chrome.runtime.getURL('offscreen.html');

async function closeCapture() {
  if (await chrome.offscreen.hasDocument()) await chrome.offscreen.closeDocument();
  await chrome.action.setBadgeText({ text: '' });
}

function messageOffscreen(message) {
  return chrome.runtime.sendMessage({ target: 'offscreen', ...message });
}

function serialize(work) {
  const result = queue.then(work);
  queue = result.catch(() => {});
  return result;
}

function isMeet(url) {
  return /^https:\/\/meet\.google\.com\/[a-z]{3}-[a-z]{4}-[a-z]{3}(?:[/?#]|$)/.test(url ?? '');
}

async function stopIfSelected(tabId) {
  if (!await chrome.offscreen.hasDocument()) return;
  await messageOffscreen({ type: 'tab-ended', tabId }).catch(() => {});
}

chrome.tabs.onRemoved.addListener(tabId => void stopIfSelected(tabId));
chrome.tabs.onReplaced.addListener((_, removedTabId) => void stopIfSelected(removedTabId));
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status === 'loading' || change.url) void stopIfSelected(tabId);
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.target !== 'worker' || ![offscreenUrl, chrome.runtime.getURL('popup.html')].includes(sender.url)) return;
  serialize(async () => {
    if (message.type === 'status') {
      return await chrome.offscreen.hasDocument() ? messageOffscreen({ type: 'status' }) : { active: false };
    }
    if (message.type === 'ended' && await chrome.offscreen.hasDocument()) {
      const status = await messageOffscreen({ type: 'status' }).catch(() => null);
      if (status?.active) return status;
    }
    if (message.type === 'ended' || message.type === 'stop') {
      await closeCapture();
      return { active: false };
    }
    if (message.type !== 'start' || sender.url === offscreenUrl) throw new Error('Unknown request.');
    if (await chrome.offscreen.hasDocument()) throw new Error('Stop the current capture first.');
    const tab = await chrome.tabs.get(message.tabId);
    if (!tab.active || !isMeet(tab.url) || tab.pendingUrl) throw new Error('Open your Google Meet call tab first.');
    try {
      await chrome.offscreen.createDocument({
        url: 'offscreen.html',
        reasons: ['USER_MEDIA'],
        justification: 'Capture audio from the selected Meet tab and keep it audible.',
      });
      const latest = await chrome.tabs.get(tab.id);
      if (latest.url !== tab.url || latest.pendingUrl || !latest.active) throw new Error('The Meet tab changed.');
      const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
      const result = await messageOffscreen({ type: 'start', streamId, tabId: tab.id, code: message.code });
      if (!result?.active) throw new Error(result?.error || 'Could not start Meet tab audio.');
      await chrome.action.setBadgeBackgroundColor({ color: '#0b775f' });
      await chrome.action.setBadgeText({ text: 'ON' });
      return result;
    } catch (error) {
      await closeCapture();
      throw error;
    }
  }).then(respond, error => respond({ error: error.message }));
  return true;
});


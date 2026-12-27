const form = document.querySelector('form');
const stop = document.querySelector('#stop');
const status = document.querySelector('#status');
const input = document.querySelector('#code');
const send = (message) => chrome.runtime.sendMessage({ target: 'worker', ...message });
const tab = chrome.tabs.query({ active: true, currentWindow: true }).then(([current]) => current);

function render(active, error) {
  form.hidden = active;
  stop.hidden = !active;
  status.textContent = error || (active ? 'Listening to the selected Meet tab.' : 'Open your Meet call and paste a fresh code.');
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  const button = form.querySelector('button');
  button.disabled = true;
  status.textContent = 'Connecting…';
  try {
    const result = await send({ type: 'start', tabId: (await tab)?.id, code: input.value.trim() });
    if (result.active) input.value = '';
    render(!!result.active, result.error);
  } catch {
    render(false, 'Reopen the extension and try again.');
  } finally {
    button.disabled = false;
  }
});

stop.addEventListener('click', async () => {
  stop.disabled = true;
  try {
    const result = await send({ type: 'stop' });
    render(!!result.error, result.error);
  } catch {
    render(true, 'Reopen the extension and try again.');
  } finally {
    stop.disabled = false;
  }
});

send({ type: 'status' }).then(result => render(!!result.active, result.error)).catch(() => render(false, 'Reopen the extension and try again.'));


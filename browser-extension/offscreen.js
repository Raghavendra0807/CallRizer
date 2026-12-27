let capture;

function release(session) {
  if (capture !== session) return;
  capture = undefined;
  session.socket?.close();
  session.stream?.getTracks().forEach(track => track.stop());
  void session.playback?.close();
  void session.encoder?.close();
}

function ended(session) {
  if (capture !== session) return;
  release(session);
  void chrome.runtime.sendMessage({ target: 'worker', type: 'ended' }).catch(() => {});
}

async function start({ streamId, tabId, code }) {
  const session = { tabId };
  capture = session;
  try {
    session.stream = await navigator.mediaDevices.getUserMedia({
      audio: { mandatory: { chromeMediaSource: 'tab', chromeMediaSourceId: streamId } },
      video: false,
    });
    if (capture !== session) {
      session.stream.getTracks().forEach(track => track.stop());
      return { error: 'The Meet tab closed or changed.' };
    }
    for (const track of session.stream.getAudioTracks()) track.addEventListener('ended', () => ended(session));
    session.playback = new AudioContext();
    session.playback.createMediaStreamSource(session.stream).connect(session.playback.destination);
    await session.playback.resume();

    session.encoder = new AudioContext({ sampleRate: 16000 });
    await session.encoder.suspend();
    await session.encoder.audioWorklet.addModule('pcm.js');
    const encoder = new AudioWorkletNode(session.encoder, 'callrizer-pcm', {
      channelCount: 1, channelCountMode: 'explicit',
    });
    session.encoder.createMediaStreamSource(session.stream).connect(encoder);
    encoder.connect(session.encoder.destination);
    if (capture !== session) return { error: 'The Meet tab closed or changed.' };
    const socket = new WebSocket('ws://127.0.0.1:8000/meet/pcm');
    session.socket = socket;
    await new Promise((resolve, reject) => {
      const timeout = setTimeout(() => reject(new Error('CallRizer did not finish connecting.')), 30000);
      const fail = () => {
        clearTimeout(timeout);
        reject(new Error('CallRizer rejected the connection. Open the desktop app and generate a fresh code.'));
      };
      socket.onopen = () => socket.send(code);
      socket.onerror = fail;
      socket.onclose = fail;
      socket.onmessage = event => {
        if (event.data !== 'ready') return fail();
        clearTimeout(timeout);
        socket.onclose = () => ended(session);
        socket.onerror = () => ended(session);
        resolve();
      };
    });
    encoder.onprocessorerror = () => ended(session);
    encoder.port.onmessage = ({ data }) => {
      if (socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 32000) {
        ended(session);
        return;
      }
      socket.send(data);
    };
    await session.encoder.resume();
    return { active: true, tabId };
  } catch (error) {
    release(session);
    return { error: error.message };
  }
}

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (message.target !== 'offscreen' || sender.id !== chrome.runtime.id) return;
  if (message.type === 'tab-ended' && capture?.tabId === message.tabId) {
    ended(capture);
  } else if (message.type === 'status') {
    respond({ active: !!capture, tabId: capture?.tabId });
  } else if (message.type === 'start' && !capture) {
    void start(message).then(respond);
    return true;
  }
});


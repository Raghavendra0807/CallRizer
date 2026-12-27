# Listen to this call only

CallRizer’s Chrome companion takes audio from one Google Meet tab. Open your call at meet.google.com first. Chrome 116 or later is required.

1. Open `chrome://extensions`, enable **Developer mode**, choose **Load unpacked**, and select the `browser-extension` directory. The Windows installer bundles this directory alongside the app resources. Pin CallRizer from Chrome’s extensions menu.
2. In the CallRizer desktop Call room, choose **Listen to this call only (Google Meet in Chrome)** and click **Start listening**.
3. With your call tab active, open the CallRizer extension, paste the code from the desktop app, and click **Listen to this call only**. Keep using Chrome normally.
4. Stop from the desktop app or extension. Closing or navigating away from the selected tab also ends the session and clears CallRizer’s call data.

Chrome plays the captured call audio back to your default output. Websites in other tabs, other apps, and your physical microphone stay outside this capture. The microphone-based reply suppression preference applies to the separate desktop audio mode. Audio from anything played inside the selected Meet tab is part of that tab’s stream.

The code expires in two minutes and cannot be reused. The companion sends short PCM frames to CallRizer at 127.0.0.1 over a dedicated socket. Chrome’s capture grant and the desktop’s one-use code are both required. The companion stores neither audio nor transcripts. CallRizer runs its existing local English transcription pipeline and clears the session on stop or loss of capture. Keep the desktop app open to receive its Windows alerts.

## Design references

- [Chrome tabCapture API](https://developer.chrome.com/docs/extensions/reference/api/tabCapture) documents the user gesture, selected tab scope, offscreen stream IDs and playback restoration.
- [Google’s Chrome extension sample](https://github.com/GoogleChrome/chrome-extensions-samples/tree/main/functional-samples/sample.tabcapture-recorder) demonstrates background tab capture (reference checkout `3070426`). CallRizer uses its capture pattern with local PCM streaming.
- [Microsoft’s process loopback sample](https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/) describes capture scoped to a Windows process tree. A browser process tree does not identify a specific tab.


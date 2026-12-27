# CallRizer 0.8.1 Windows beta candidate

CallRizer alerts you when someone addresses you in an English-language call on Windows. The speech models run locally. The initial Parakeet download is about 630 MiB. Use the release’s **Windows setup `.exe`** and verify both its SHA-256 and its Authenticode publisher before company deployment.

## Try the alert

1. Enter the name callers use for you. Download the required speech models and select the same output in the meeting app and CallRizer. Play a test sound through the meeting app and look for **Sound detected**. You can route other apps to another device through Windows Volume mixer when you have a second output.
2. Start listening. Ask a caller to speak a short phrase, then select **Name callers** and rename their detected speaker for the session. Choose the wait time under **Settings → Alert behavior**. Three seconds is the default, and **No extra wait** skips the reply window. The recognizer still needs time to finish the phrase.
3. Leave **Skip alerts when my microphone hears me speak** off if you often mute yourself or work near other speakers. Turn on **Hide names and quotes in pop-ups and the floating monitor** before sharing your desktop if others should see only generic alerts. The Call room and Transcript can still display text when shared.
4. Use **Test desktop pop-up** to check the display with a built-in sample. To verify the live path, have a second device in the same Meet ask a directed question. Try silence, a prompt reply with suppression enabled, a muted reply with suppression disabled, a third-person mention, and unrelated output audio. Measure from the end of the caller's speech to the visible alert. Select **Stop listening** and check that the pop-up, transcript, and alert history clear.

## Send beta feedback

Include the version, Windows version, call app, input and output type, and whether the alert was absent, late, or wrong. Use fictional sample words if needed. Leave call audio, actual transcripts, names, and logs out of the report. [Open a CallRizer beta feedback issue](https://github.com/Raghavendra0807/CallRizer/issues/new?title=Windows%20beta%20feedback&body=CallRizer%20version%3A%0AWindows%20version%3A%0ACall%20app%3A%0AInput%20and%20output%20type%3A%0AWhat%20happened%3A%0A%0APlease%20omit%20call%20audio%2C%20transcripts%2C%20names%2C%20and%20logs.)

## Publisher verification

To distribute a publicly trusted installer, the release owner needs an Authenticode signing credential from a trusted CA or a public-trust Artifact Signing profile. Configure it on the build machine, timestamp the signature, and verify the main executable, bundled CallRizer backend executable, and final installer using the normal Windows Authenticode policy. Generate the distributed checksum after signing, since signing changes the file bytes. [Microsoft signing and verification](https://learn.microsoft.com/en-us/windows/win32/seccrypto/using-signtool-to-sign-a-file)

For a certificate in the current Windows user’s certificate store, `build_signed_windows_installer.ps1` accepts its thumbprint and the issuer’s HTTPS timestamp URL. It signs the backend before bundling, asks Tauri to sign the desktop app and installer, then requires valid signatures from that signer and timestamps before writing the checksum. A managed signing profile can instead be wired through Tauri’s custom signing command. [Tauri signing configuration](https://v2.tauri.app/distribute/sign/windows/)

The public release page and any real-call demo should be updated once the exact candidate installer and two-device Meet test have been verified. Keep the beta free while gathering feedback from repeat users.

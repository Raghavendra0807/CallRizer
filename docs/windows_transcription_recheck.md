# Windows transcription recheck

The test replayed the cached public two-speaker sample `1-two-speakers-en.wav` as 100 ms chunks. The reference contains 33 words. Word counts ignore punctuation and case. The noisy variant used additive white noise at 10 dB SNR.

| Test | Observation |
| --- | --- |
| Whisper Base with the previous segmentation | 2 word errors on the clean sample |
| Whisper Base with 600 ms pre-roll and a 650 ms pause threshold | 0 word errors on the clean sample, 6 with added noise |
| Whisper Small on the noisy sample | 1 word error. One phrase took over 6 seconds including the pause threshold during a concurrent benchmark. |
| Windows Realtek playback and WASAPI loopback, with Base and English selected | Four complete phrases. Mean delay from speech end to transcript was 3.11 seconds. |
| CAM++ speaker attribution | In the Windows playback test, each speaker's two phrases received the same ID and the two speakers received different IDs. |

At the time of this recheck, the backend used Base by default for CPU latency. The Windows run used a local recording, and Windows reported intermittent capture discontinuity warnings. Live call codecs, overlapping voices, mixed-language calls, and desktop alert delivery latency still require separate measurements.

## English beta model comparison

The comparison used two public English FLEURS clips and three synthetic demo clips, with 41 reference words in each condition. The noisy condition added white noise at 10 dB SNR. Median and p95 are warmed recognition time on this Windows CPU over ten clip/condition combinations. Word errors ignore punctuation and case. Numeric spellings count as errors when the words differ.

| Model | Clean word errors | Noisy word errors | Median | p95 |
| --- | ---: | ---: | ---: | ---: |
| Whisper Base INT8 | 11 | 11 | 1.29 s | 1.39 s |
| Whisper Small INT8 | 5 | 11 | 4.17 s | 4.53 s |
| Moonshine Medium Streaming, using a pre-segmented clip | 7 | 23 | 0.69 s | 1.39 s |
| NVIDIA Parakeet TDT v2 INT8, four threads | 3 | 8 | 0.80 s | 0.90 s |

Parakeet is the English beta default. It rendered “Raghav” as “Ragov” on the share-screen clip. CallRizer can match that spelling to the configured name in a direct request while preserving the recognition output in the alert.

A real-time-paced replay over separate call and microphone buffers produced the share-screen transcript 1.56 seconds after the caller finished. The unanswered request triggered the backend alert after 3.26 seconds. The same request with a short spoken reply and a third-person mention both stayed quiet. This measured the backend event before Windows renders the pop-up.

Silero detected speech in all 12 clips in each VAD condition, including the short reply, with zero clips having detections well outside the speech region. FireRedVAD at a 0.5 threshold detected 10 of 12 clips in each noisy condition. A 0.3 threshold recovered the misses and produced false detections in three clips at 10 dB and nine at 0 dB. WebRTC VAD mode 2 produced false detections in ten clips at 10 dB. This replay supports keeping Silero for the beta. It does not establish performance with real call codecs, overlapping speech, or background voices.

## Windows English private beta 0.8.0

The earlier phone-to-PC Meet trial missed the alert after incorrectly transcribing the name and request. The candidate gives the local recognizer the user's configured English names and aliases for incoming audio. It retains the three-second response window and only shows a live popup for an eligible unanswered request.

| Check | Previous capture or decoder | Candidate |
| --- | --- | --- |
| Nine clean scripted clips, 47 reference words | 4 word errors, 5 of 5 directed turns recognized | 0 word errors, 5 of 5 directed turns recognized |
| Same clips through 16 kbps Opus, band-pass filtering and 14 dB additive noise | 4 word errors, 4 of 5 directed turns recognized | 0 word errors, 5 of 5 directed turns recognized |
| Unrelated statements, a group question and a question for another person | 0 of 8 wrongly classified as directed across both conditions | 0 of 8 wrongly classified as directed across both conditions |
| Real Windows loopback with eight injected 170 ms scheduling delays | 22 capture warnings, “Rav, share your screen” | 0 capture warnings, “Raghav, share your screen” |
| Continuous injected delays of 170 ms after every 100 ms read | 76 capture warnings and no transcript | 62 capture warnings and an approximate transcript |

The candidate took about 0.66 seconds per clean clip and 0.79 seconds per degraded clip in the nine-clip decoder test. In a separate real-time two-stream replay it produced the request at 1.50 seconds and emitted an unanswered-request event at 3.19 seconds. The replied request and third-person mention stayed quiet. These are test results from one Windows PC. They do not measure visible pop-up timing on a live Meet, and the continuous scheduling-stall test shows that a heavily overloaded capture thread can still lose data.

On two held-out human FLEURS clips, both builds made one word error clean and 11 on the degraded clips, out of 31 reference words per condition. Neither decoder invented a directed request. The main gain in this sample is recognition of configured names. The candidate still struggles with some degraded speech.

The 0.8.0 privacy replay produced and then cleared a real transcript and alert. It recorded zero Python network attempts, opened no files for writing while capture was active, and left no speech or transcript in the isolated app-data folder. Release tests also cover the localhost credential, browser-origin validation, English-only startup, and discarding late inference after Stop.

For private beta promotion, describe the build as **English-only, on-device, and available to test on Windows**. Use the same two-device Meet setup to verify an unanswered request, a prompt reply, and a third-person mention. Confirm that **Stop listening** leaves both audio streams stopped and shows zero transcript segments and alert history. The updated installer still needs an Authenticode signing certificate before it can be signed for wider distribution.

### Reference repositories

- The candidate uses the existing Sherpa-ONNX runtime with its per-stream contextual name hints and the existing Silero voice detector. [Sherpa-ONNX](https://github.com/k2-fsa/sherpa-onnx) · [Hotword documentation](https://k2-fsa.github.io/sherpa/onnx/hotwords/index.html) · [Silero VAD](https://github.com/snakers4/silero-vad)
- Noise suppression, streaming, and additional diarization remain evaluation areas. [Microsoft DNS Challenge](https://github.com/microsoft/DNS-Challenge) · [WhisperLiveKit](https://github.com/QuentinFuxa/WhisperLiveKit) · [SimulStreaming](https://github.com/ufal/SimulStreaming) · [pyannote.audio](https://github.com/pyannote/pyannote-audio)
- Development workflow references stay outside the CallRizer runtime. Persistent agent memory is outside the beta's call-data design. [Superpowers](https://github.com/obra/superpowers) · [Claude Mem](https://github.com/thedotmack/claude-mem) · [Context7](https://github.com/upstash/context7) · [OpenAI skills](https://github.com/openai/skills)

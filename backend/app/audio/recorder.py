"""Open Windows capture streams without forcing stereo endpoints into mono."""

from contextlib import ExitStack, contextmanager

from app.core.logging import logger


@contextmanager
def open_capture_recorder(device, target_rate: int):
    channels = device.channels
    with ExitStack() as stack:
        # Prefer rates commonly used by the shared Windows audio engine. Give
        # WASAPI room to absorb scheduling delays while still reading 100 ms at a time.
        for rate in dict.fromkeys((48000, 44100, target_rate)):
            try:
                recorder = stack.enter_context(device.recorder(
                    samplerate=rate, channels=channels, blocksize=round(rate * 0.3),
                ))
            except Exception as exc:
                logger.warning("Audio device %s could not open at %d Hz: %s", device.name, rate, exc)
                last_error = exc
            else:
                yield recorder
                return
        raise RuntimeError(f"Could not open {device.name} at any supported capture rate") from last_error

"""Audio device enumeration and lookup service."""

from typing import List, Optional
import soundcard as sc

from app.audio.models import AudioDeviceInfo, AudioDeviceListResponse
from app.core.logging import logger


def enumerate_audio_devices() -> AudioDeviceListResponse:
    """Enumerate all available physical microphones and output speakers.
    
    Identifies default input and output devices. Loopback devices are excluded
    from the microphone list to ensure clean separation between physical microphones
    and system loopback streams.
    """
    mics: List[AudioDeviceInfo] = []
    speakers: List[AudioDeviceInfo] = []
    default_mic_id: Optional[str] = None
    default_spk_id: Optional[str] = None

    # Determine default microphone
    try:
        default_mic = sc.default_microphone()
        if default_mic:
            default_mic_id = str(default_mic.id)
    except Exception as exc:
        logger.warning("Could not determine default microphone: %s", exc)

    # Determine default speaker
    try:
        default_spk = sc.default_speaker()
        if default_spk:
            default_spk_id = str(default_spk.id)
    except Exception as exc:
        logger.warning("Could not determine default speaker: %s", exc)

    # Enumerate input microphones (physical mics only, include_loopback=False)
    try:
        available_mics = sc.all_microphones(include_loopback=False)
        for mic in available_mics:
            mic_id = str(mic.id)
            mics.append(
                AudioDeviceInfo(
                    id=mic_id,
                    name=mic.name,
                    channels=getattr(mic, "channels", 1),
                    is_default=(mic_id == default_mic_id),
                    is_loopback=False,
                )
            )
    except Exception as exc:
        logger.error("Failed to enumerate microphones: %s", exc)

    # Enumerate output speakers
    try:
        available_speakers = sc.all_speakers()
        for spk in available_speakers:
            spk_id = str(spk.id)
            speakers.append(
                AudioDeviceInfo(
                    id=spk_id,
                    name=spk.name,
                    channels=getattr(spk, "channels", 2),
                    is_default=(spk_id == default_spk_id),
                    is_loopback=False,
                )
            )
    except Exception as exc:
        logger.error("Failed to enumerate speakers: %s", exc)

    return AudioDeviceListResponse(
        microphones=mics,
        speakers=speakers,
        default_microphone_id=default_mic_id,
        default_speaker_id=default_spk_id,
    )


def get_microphone_device(device_id: Optional[str] = None):
    """Retrieve a SoundCard microphone object by ID or return default."""
    if device_id:
        try:
            return sc.get_microphone(id=device_id, include_loopback=False)
        except Exception as exc:
            raise RuntimeError("The selected microphone is unavailable. Select another input in Settings.") from exc
    
    return sc.default_microphone()


def get_loopback_device(speaker_id: Optional[str] = None):
    """Retrieve a SoundCard loopback microphone corresponding to a speaker ID or default."""
    target_speaker_id = speaker_id
    if not target_speaker_id:
        def_spk = sc.default_speaker()
        if not def_spk:
            raise RuntimeError("No default speaker available for system loopback capture.")
        target_speaker_id = str(def_spk.id)

    try:
        return sc.get_microphone(id=target_speaker_id, include_loopback=True)
    except Exception as exc:
        logger.error("Failed to acquire loopback device for speaker '%s': %s", target_speaker_id, exc)
        raise RuntimeError(f"Could not bind loopback capture for speaker '{target_speaker_id}': {exc}") from exc


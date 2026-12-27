"""Local English transcription with NVIDIA Parakeet TDT v2 and Sherpa-ONNX."""

import hashlib
import re
import threading
import time
import uuid
from pathlib import Path
from collections.abc import Callable, Iterable

from app.core.config import settings
from app.transcription.models import SpeechSegment, TranscriptSegment

PARAKEET_MODEL = "parakeet"
PARAKEET_FILES = {
    "encoder.int8.onnx": (652_282_309, "92a10bd9c23936ea0566c29f963bc57c2a5df4261b6a8921c39abea66557ca8b"),
    "decoder.int8.onnx": (7_257_753, "4d097bae3bac5c96018d5293ba39f1b657296102b142affda40378f38b020f41"),
    "joiner.int8.onnx": (1_739_080, "77a29f3e5ac7d37074e0af465391b80f314015d5b97f0f90c6c7767f1d56f428"),
    "tokens.txt": (9_384, "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d"),
}
PARAKEET_URL = (
    "https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8/"
    "resolve/84b478d/"
)
PARAKEET_BYTES = sum(size for size, _ in PARAKEET_FILES.values())


def parakeet_model_dir() -> Path:
    return settings.MODELS_DIR / PARAKEET_MODEL


def parakeet_files_ready(directory: Path) -> bool:
    try:
        return all((directory / name).stat().st_size == size for name, (size, _) in PARAKEET_FILES.items())
    except OSError:
        return False


def encode_names(names: Iterable[str], vocabulary: dict[str, int]) -> str:
    """Encode each English alias with the model's own word-piece vocabulary."""
    phrases = set()
    for name in names:
        words = name.strip().split()
        if not words or len(name) > 48 or name.casefold().strip() == "you":
            continue
        if not all(re.fullmatch(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", word) for word in words):
            continue
        tokens = []
        for word in words:
            surface = "▁" + word.title()
            candidates: list[tuple[int, tuple[str, ...]] | None] = [None] * (len(surface) + 1)
            candidates[0] = (0, ())
            for end in range(1, len(surface) + 1):
                for start in range(end):
                    prefix = candidates[start]
                    piece = surface[start:end]
                    if prefix is None or piece not in vocabulary:
                        continue
                    cost = prefix[0] + 1000 + vocabulary[piece]
                    if candidates[end] is None or cost < candidates[end][0]:
                        candidates[end] = (cost, (*prefix[1], piece))
            if candidates[-1] is None:
                break
            tokens.extend(candidates[-1][1])
        else:
            phrases.add(" ".join(tokens))
            if len(phrases) >= 12:
                break
    return "/".join(sorted(phrases))


class ParakeetEngine:
    model_size = PARAKEET_MODEL
    device = "cpu"
    compute_type = "int8"

    def __init__(self, model_dir: Path | None = None, get_names: Callable[[], Iterable[str]] = tuple) -> None:
        self._model_dir = model_dir
        self._model = None
        self._get_names = get_names
        self._vocabulary: dict[str, int] = {}
        self._lock = threading.Lock()

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    def load_model(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            directory = self._model_dir or parakeet_model_dir()
            if not parakeet_files_ready(directory):
                raise RuntimeError("Download NVIDIA Parakeet in Settings → Speech models first.")
            for name, (_, expected_hash) in PARAKEET_FILES.items():
                with (directory / name).open("rb") as asset:
                    if hashlib.file_digest(asset, "sha256").hexdigest() != expected_hash:
                        raise RuntimeError(f"Parakeet file {name} failed integrity verification. Download the model again.")

            from sherpa_onnx import OfflineRecognizer

            tokens_file = directory / "tokens.txt"
            self._vocabulary = {
                token: int(index) for token, index in
                (line.rsplit(maxsplit=1) for line in tokens_file.read_text(encoding="utf8").splitlines() if line.strip())
            }
            self._model = OfflineRecognizer.from_transducer(
                encoder=str(directory / "encoder.int8.onnx"),
                decoder=str(directory / "decoder.int8.onnx"),
                joiner=str(directory / "joiner.int8.onnx"),
                tokens=str(tokens_file),
                num_threads=4,
                model_type="nemo_transducer",
                decoding_method="modified_beam_search",
                max_active_paths=4,
                hotwords_score=1.5,
            )

    def transcribe_segment(self, segment: SpeechSegment, language: str | None = None) -> list[TranscriptSegment]:
        if not len(segment.audio):
            return []
        self.load_model()
        with self._lock:
            names = encode_names(self._get_names(), self._vocabulary) if segment.source == "system_audio" else ""
            stream = self._model.create_stream(hotwords=names or None)
            stream.accept_waveform(segment.sample_rate, segment.audio)
            self._model.decode_stream(stream)
            result = stream.result

        text = result.text.strip()
        if not text:
            return []

        start = segment.start_time + (max(0.0, result.timestamps[0]) if result.timestamps else 0.0)
        end = max(start, segment.end_time)
        return [TranscriptSegment(
            id=str(uuid.uuid4()), text=text, source=segment.source,
            start_time=round(start, 3), end_time=round(end, 3),
            duration=round(end - start, 3), created_at=time.time(), language="en",
        )]

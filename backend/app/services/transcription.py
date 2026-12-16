"""Speech-to-text with faster-whisper (word-level timestamps)."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services import media

logger = logging.getLogger(__name__)

_models: dict[tuple[str, str, str, str | None], Any] = {}
_lock = threading.Lock()


class TranscriptionUnavailable(Exception):
    """Raised when faster-whisper is not installed or the model cannot load."""


def _get_model(settings: Settings) -> Any:
    key = (
        settings.whisper_model,
        settings.whisper_device,
        settings.whisper_compute_type,
        settings.models_cache_dir,
    )
    model = _models.get(key)
    if model is not None:
        return model
    with _lock:
        model = _models.get(key)
        if model is not None:
            return model
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:  # noqa: BLE001
            raise TranscriptionUnavailable(
                "faster-whisper is not installed on the worker host."
            ) from exc
        download_root = None
        if settings.model_cache_path is not None:
            root = settings.model_cache_path / "whisper"
            root.mkdir(parents=True, exist_ok=True)
            download_root = str(root)
        try:
            model = WhisperModel(
                settings.whisper_model,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute_type,
                download_root=download_root,
            )
        except Exception as exc:  # noqa: BLE001
            raise TranscriptionUnavailable(f"Could not load the whisper model: {exc}") from exc
        _models[key] = model
    return model


def transcribe_wav(wav_path: Path, settings: Settings) -> dict[str, Any]:
    """Transcribe a 16 kHz mono wav file. Returns text, language and word-timed segments."""
    model = _get_model(settings)
    try:
        samples = media.load_wav_mono(wav_path)
    except media.MediaError as exc:
        raise TranscriptionUnavailable(str(exc)) from exc
    if len(samples) == 0:
        return {"language": None, "text": "", "segments": []}
    try:
        raw_segments, info = model.transcribe(samples, word_timestamps=True, beam_size=5)
        segments: list[dict[str, Any]] = []
        for index, segment in enumerate(raw_segments):
            text = (segment.text or "").strip()
            if not text:
                continue
            words = []
            for word in segment.words or []:
                token = (word.word or "").strip()
                if not token:
                    continue
                words.append(
                    {
                        "word": token,
                        "start": round(float(word.start), 3),
                        "end": round(float(word.end), 3),
                        "probability": round(float(word.probability), 4),
                    }
                )
            segments.append(
                {
                    "segment_index": index,
                    "start_seconds": round(float(segment.start), 3),
                    "end_seconds": round(float(segment.end), 3),
                    "text": text,
                    "words": words,
                }
            )
        # Re-index after dropping empty segments so (footage_id, segment_index) stays contiguous.
        for position, segment in enumerate(segments):
            segment["segment_index"] = position
    except Exception as exc:  # noqa: BLE001
        raise TranscriptionUnavailable(f"Transcription failed: {exc}") from exc
    language = getattr(info, "language", None)
    return {
        "language": language,
        "text": " ".join(segment["text"] for segment in segments).strip(),
        "segments": segments,
    }

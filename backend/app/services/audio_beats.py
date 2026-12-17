"""Beat detection for user songs (Gym Edits and Vlog Edits).

No third-party beat library is needed: FFmpeg decodes the song to mono PCM and
numpy computes a spectral-flux onset envelope, tempo (autocorrelation) and a
beat grid. The result is deterministic for the same audio file.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 22050
HOP = 512
N_FFT = 1024
MAX_ANALYZE_SECONDS = 240.0


class BeatAnalysisError(ValueError):
    """Raised when a song file cannot be decoded or has no clear beat."""


def _decode_mono(path: Path, ffmpeg_binary: str) -> np.ndarray:
    result = subprocess.run(
        [
            ffmpeg_binary,
            "-v",
            "error",
            "-t",
            f"{MAX_ANALYZE_SECONDS:.1f}",
            "-i",
            str(path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(SAMPLE_RATE),
            "-f",
            "s16le",
            "-",
        ],
        capture_output=True,
        timeout=120,
        check=False,
    )
    if result.returncode != 0 or not result.stdout:
        detail = (result.stderr or b"").decode(errors="replace").strip()[-200:]
        raise BeatAnalysisError(
            f"Could not read the song audio with FFmpeg. {detail}".strip()
        )
    samples = np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32)
    if samples.size < SAMPLE_RATE:
        raise BeatAnalysisError("The song is too short to analyze. Use a clip over 1 second.")
    return samples / 32768.0


def _onset_envelope(samples: np.ndarray) -> np.ndarray:
    if samples.size < N_FFT:
        raise BeatAnalysisError("The song is too short to analyze.")
    frames = 1 + (samples.size - N_FFT) // HOP
    window = np.hanning(N_FFT).astype(np.float32)
    index = np.arange(N_FFT)[None, :] + HOP * np.arange(frames)[:, None]
    magnitudes = np.abs(np.fft.rfft(samples[index] * window, axis=1))
    flux = np.maximum(0.0, np.diff(magnitudes, axis=0)).sum(axis=1)
    envelope = np.concatenate([[0.0], flux]).astype(np.float32)
    # Remove the slow loudness trend so only attacks stand out.
    kernel = np.ones(21, dtype=np.float32) / 21.0
    trend = np.convolve(envelope, kernel, mode="same")
    envelope = np.maximum(0.0, envelope - trend)
    max_value = float(envelope.max())
    if max_value <= 1e-6:
        raise BeatAnalysisError(
            "This song has no clear beat. Use a song with a steady rhythm."
        )
    envelope /= max_value
    # Light smoothing so single-frame spikes do not dominate.
    envelope = np.convolve(envelope, np.array([0.25, 0.5, 0.25]), mode="same")
    return envelope


def _estimate_bpm(envelope: np.ndarray) -> float:
    frame_seconds = HOP / SAMPLE_RATE
    centered = envelope - envelope.mean()
    autocorr = np.correlate(centered, centered, mode="full")[centered.size - 1 :]
    min_bpm, max_bpm = 60.0, 200.0
    min_lag = max(1, int(60.0 / max_bpm / frame_seconds))
    max_lag = min(autocorr.size - 1, int(60.0 / min_bpm / frame_seconds))
    if max_lag <= min_lag:
        raise BeatAnalysisError("The song is too short to find a tempo.")
    segment = autocorr[min_lag : max_lag + 1]
    lag = int(np.argmax(segment)) + min_lag
    bpm = 60.0 / (lag * frame_seconds)
    # Fold half/double time into a practical edit range.
    while bpm < 70.0:
        bpm *= 2.0
    while bpm > 180.0:
        bpm /= 2.0
    return bpm


def _beat_grid(envelope: np.ndarray, bpm: float) -> list[float]:
    frame_seconds = HOP / SAMPLE_RATE
    period_frames = 60.0 / bpm / frame_seconds
    best_phase = 0.0
    best_score = -1.0
    steps = max(1, int(round(period_frames)))
    for phase_index in range(steps):
        phase = phase_index
        score = 0.0
        k = 0
        while True:
            frame = phase + k * period_frames
            position = int(round(frame))
            if position >= envelope.size:
                break
            window = envelope[max(0, position - 2) : min(envelope.size, position + 3)]
            score += float(window.max())
            k += 1
        if score > best_score:
            best_score = score
            best_phase = float(phase)
    offset_seconds = best_phase * frame_seconds
    period_seconds = 60.0 / bpm
    duration = (envelope.size - 1) * frame_seconds
    beats: list[float] = []
    t = offset_seconds
    while t <= duration + 1e-6:
        beats.append(round(t, 3))
        t += period_seconds
    return beats


def analyze_song(path: Path, *, ffmpeg_binary: str = "ffmpeg") -> dict[str, Any]:
    """Return duration, bpm, beat times and downbeat times for an audio file."""
    if not path.is_file() or path.stat().st_size == 0:
        raise BeatAnalysisError("The song file is missing.")
    samples = _decode_mono(path, ffmpeg_binary)
    duration = samples.size / SAMPLE_RATE
    envelope = _onset_envelope(samples)
    bpm = _estimate_bpm(envelope)
    beats = _beat_grid(envelope, bpm)
    if len(beats) < 2:
        raise BeatAnalysisError(
            "This song has too few beats to cut an edit. Use a longer song."
        )
    # Keep the grid inside the decoded duration.
    beats = [beat for beat in beats if beat < duration - 0.02]
    if len(beats) < 2:
        raise BeatAnalysisError(
            "This song has too few beats to cut an edit. Use a longer song."
        )
    downbeats = beats[::4]
    return {
        "duration_seconds": round(duration, 3),
        "bpm": round(bpm, 2),
        "beats": beats,
        "downbeats": downbeats,
    }

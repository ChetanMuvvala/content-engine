"""Measured audio features for reference analysis (numpy only).

Detects onset times from the spectral flux envelope, estimates a tempo (BPM)
from the autocorrelation of that envelope when the pulse is clear, and measures
loudness and background level. SFX classification is not done here.
"""

from __future__ import annotations

from typing import Any, Iterable

FRAME_LEN = 1024
HOP = 512


def _empty(has_audio: bool = False) -> dict[str, Any]:
    return {
        "has_audio": has_audio,
        "onset_count": 0,
        "beat_markers": [],
        "music_bpm": None,
        "tempo_strength": 0.0,
        "background_db": None,
        "loudness_db": None,
        "background_audio_present": False,
        "speech_coverage": 0.0,
        "sfx_count": 0,
    }


def _spectral_flux(samples: Any, np: Any) -> Any:
    if len(samples) < FRAME_LEN:
        samples = np.pad(samples, (0, FRAME_LEN - len(samples)))
    window = np.hanning(FRAME_LEN).astype("float32")
    frame_count = 1 + (len(samples) - FRAME_LEN) // HOP
    flux = np.zeros(frame_count, dtype="float32")
    previous_total: float | None = None
    block = 1024
    for start in range(0, frame_count, block):
        stop = min(frame_count, start + block)
        offsets = np.arange(FRAME_LEN)[None, :] + HOP * np.arange(start, stop)[:, None]
        frames = samples[offsets] * window
        magnitude = np.abs(np.fft.rfft(frames, axis=1)).astype("float32")
        diffs = np.maximum(0.0, magnitude[1:] - magnitude[:-1]).sum(axis=1)
        if start > 0:
            first_total = float(magnitude[0].sum())
            diffs[0] += max(0.0, first_total - (previous_total or 0.0))
        flux[start + 1 : start + 1 + len(diffs)] = diffs
        previous_total = float(magnitude[-1].sum())
    return flux


def _estimate_bpm(flux_norm: Any, frame_rate: float, np: Any) -> tuple[float | None, float]:
    if len(flux_norm) < 8:
        return None, 0.0
    env = flux_norm.astype("float64") - float(flux_norm.mean())
    if not bool(np.any(env)):
        return None, 0.0
    n = len(env)
    size = 1 << (2 * n - 1).bit_length()
    spectrum = np.fft.rfft(env, size)
    acf = np.fft.irfft(spectrum * np.conj(spectrum), size)[:n]
    if acf[0] <= 0:
        return None, 0.0
    acf = acf / acf[0]
    lag_min = max(1, int(round(frame_rate * 60.0 / 200.0)))
    lag_max = min(n - 1, int(round(frame_rate * 60.0 / 60.0)))
    if lag_max <= lag_min:
        return None, 0.0
    segment = acf[lag_min : lag_max + 1]
    best = int(np.argmax(segment)) + lag_min
    strength = float(acf[best])
    if strength < 0.12:
        return None, round(strength, 3)
    bpm = 60.0 * frame_rate / best
    while bpm < 70:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    return round(bpm, 1), round(strength, 3)


def analyze_audio(
    samples: Any,
    *,
    sample_rate: int = 16000,
    duration_seconds: float,
    speech_spans: Iterable[tuple[float, float]] | None = None,
) -> dict[str, Any]:
    """Analyze mono float samples in [-1, 1]. Returns measured audio facts."""
    if samples is None:
        return _empty(False)
    try:
        import numpy as np
    except Exception:  # noqa: BLE001 - worker dependency
        return _empty(False)
    data = np.asarray(samples, dtype="float32").reshape(-1)
    if data.size == 0:
        return _empty(False)

    result = _empty(True)
    duration = max(float(duration_seconds), 1e-3)

    span_total = 0.0
    for start, end in speech_spans or []:
        lo = max(0.0, float(start))
        hi = min(duration, float(end))
        if hi > lo:
            span_total += hi - lo
    result["speech_coverage"] = round(min(1.0, span_total / duration), 3)

    # Loudness envelope (50 ms windows).
    window = max(1, int(sample_rate * 0.05))
    count = data.size // window
    if count > 0:
        blocks = data[: count * window].reshape(count, window)
        rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    else:
        rms = np.array([float(np.sqrt(np.mean(data * data)))], dtype="float32")
    db = 20.0 * np.log10(rms + 1e-9)
    result["loudness_db"] = round(float(np.percentile(db, 95)), 1)
    result["background_db"] = round(float(np.percentile(db, 20)), 1)
    result["background_audio_present"] = bool(float(result["background_db"]) > -45.0)

    # Onsets and tempo.
    flux = _spectral_flux(data, np)
    peak = float(flux.max()) if flux.size else 0.0
    if peak > 0:
        flux_norm = flux / peak
        frame_rate = sample_rate / float(HOP)
        threshold = float(flux_norm.mean() + 0.8 * flux_norm.std())
        onsets: list[float] = []
        last = -1.0
        for i in range(1, len(flux_norm) - 1):
            if (
                flux_norm[i] > threshold
                and flux_norm[i] >= flux_norm[i - 1]
                and flux_norm[i] > flux_norm[i + 1]
            ):
                t = i / frame_rate
                if t - last >= 0.15 and t <= duration:
                    onsets.append(round(t, 2))
                    last = t
        if len(onsets) > 200:
            onsets = onsets[:200]
        result["beat_markers"] = onsets
        result["onset_count"] = len(onsets)
        if len(onsets) >= 4:
            bpm, strength = _estimate_bpm(flux_norm, frame_rate, np)
            result["music_bpm"] = bpm
            result["tempo_strength"] = strength
    return result

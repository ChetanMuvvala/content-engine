from __future__ import annotations

import os
import wave

import numpy as np
import pytest

from app.core.config import Settings
from app.services import audio_beats, style_engines, style_kit, style_vlog_edits
from tests.helpers import TEST_FFMPEG, TEST_FFPROBE, make_video


def _settings() -> Settings:
    return Settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


def _click_song(path, *, bpm: float = 120.0, seconds: float = 12.0) -> None:
    sample_rate = 22050
    period = 60.0 / bpm
    samples = np.zeros(int(sample_rate * seconds), dtype=np.float32)
    for beat in range(int(seconds / period)):
        start = int(beat * period * sample_rate)
        count = int(0.05 * sample_rate)
        t = np.arange(count) / sample_rate
        samples[start : start + count] += (
            0.8 * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 40)
            + 0.5 * np.sin(2 * np.pi * 120 * t) * np.exp(-t * 25)
        )
    pcm = np.int16(np.clip(samples, -1, 1) * 32767)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def _song_meta(tmp_path) -> dict:
    path = tmp_path / "click120.wav"
    _click_song(path)
    return audio_beats.analyze_song(path, ffmpeg_binary=TEST_FFMPEG)


def test_song_analysis_finds_beats(tmp_path) -> None:
    meta = _song_meta(tmp_path)
    assert 118.0 <= meta["bpm"] <= 122.0
    assert meta["duration_seconds"] == pytest.approx(12.0, abs=0.2)
    assert len(meta["beats"]) >= 20
    assert meta["beats"][0] == pytest.approx(0.0, abs=0.08)
    assert meta["beats"][1] == pytest.approx(0.5, abs=0.08)
    assert meta["downbeats"][0] <= meta["beats"][0] + 0.08
    assert len(meta["downbeats"]) == len(meta["beats"][::4])


def test_plan_cuts_on_the_beat_with_title_and_place(tmp_path) -> None:
    meta = _song_meta(tmp_path)
    plan = style_vlog_edits.build_plan(
        [],
        4.0,
        song_meta=meta,
        options={"title": "one day|two wheels", "place": "Lisbon"},
    )
    assert plan["style"] == "vlog-edits"
    assert plan["dur"] == 4.0
    assert plan["bpm"] == meta["bpm"]
    assert plan["title"] == "ONE DAY|TWO WHEELS"
    assert plan["place"] == "LISBON"
    assert plan["cuts"][0] == 0.0
    assert len(plan["shots"]) == len(plan["cuts"])
    assert len(plan["shots"]) >= 4
    period = 60.0 / meta["bpm"]
    # Every cut lands on a beat or half beat within 50 ms.
    for cut in plan["cuts"]:
        remainder = min((cut / (period / 2)) % 1.0, 1 - (cut / (period / 2)) % 1.0)
        assert remainder * (period / 2) <= 0.06, cut
    title = plan["titles"][0]
    place = plan["places"][0]
    assert title["at"] == 0.07
    assert place["at"] == pytest.approx(title["end"], abs=0.01)
    assert place["end"] > place["at"]
    assert place["end"] <= plan["dur"]
    assert plan["flashes"] and all(f["at"] > 0 for f in plan["flashes"])
    assert len(plan["windows"]) <= 2
    assert all(w["at"] < w["end"] for w in plan["windows"])
    assert plan["rec"]["on"] is True
    assert plan["grade"]["warm"] == 1.0


def test_plan_is_lenient_without_song_and_handles_short_clip() -> None:
    plan = style_vlog_edits.build_plan([], 4.0)
    assert plan["dur"] == 4.0
    assert plan["bpm"] == 120.0
    assert plan["cuts"][0] == 0.0
    short = style_vlog_edits.build_plan([], 1.2, song_meta={"bpm": 120.0, "beats": [0.0, 0.5, 1.0], "duration_seconds": 12.0})
    assert short["dur"] == 1.2
    assert all(cut <= 1.2 for cut in short["cuts"])
    with pytest.raises(style_kit.StylePlanError):
        style_vlog_edits.build_plan([], 0.1)


def test_missing_song_is_reported(tmp_path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"not a real video")
    with pytest.raises(style_kit.StyleRenderError, match="needs a song"):
        style_vlog_edits.render_clip(
            source,
            tmp_path / "out.mp4",
            duration=4.0,
            start_seconds=0.0,
            width=540,
            height=960,
            has_audio=True,
            settings=_settings(),
        )


def test_engine_is_dispatched() -> None:
    assert style_engines.engine_available("vlog-edits") is True
    assert style_engines.build_plan("vlog-edits", [], 4.0)["style"] == "vlog-edits"


@pytest.mark.skipif(
    os.environ.get("RUN_VLOG_RENDER_TESTS") != "1",
    reason="set RUN_VLOG_RENDER_TESTS=1 for the live render test",
)
def test_render_live_preview(tmp_path) -> None:
    settings = _settings()
    source = make_video(tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech")
    song = tmp_path / "song.wav"
    _click_song(song)
    meta = audio_beats.analyze_song(song, ffmpeg_binary=TEST_FFMPEG)
    output = tmp_path / "vlog.mp4"
    result = style_vlog_edits.render_clip(
        source,
        output,
        duration=4.0,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=True,
        settings=settings,
        music_path=song,
        song_meta=meta,
        options={"title": "ONE DAY|TWO WHEELS", "place": "LISBON"},
    )
    assert (result["width"], result["height"]) == (540, 960)
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["plan"]["style"] == "vlog-edits"

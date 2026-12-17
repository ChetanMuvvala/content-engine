from __future__ import annotations

import os
import wave
from pathlib import Path

import numpy as np
import pytest

from app.core.config import Settings
from app.services import audio_beats, style_gym_edits, style_kit
from tests.helpers import TEST_FFMPEG, TEST_FFPROBE, ffmpeg_available, make_video


def _settings() -> Settings:
    return Settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


def _song_meta() -> dict:
    period = 0.5
    beats = [round(index * period, 3) for index in range(24)]
    return {
        "duration_seconds": 12.0,
        "bpm": 120.0,
        "beats": beats,
        "downbeats": beats[::4],
    }


def _make_click_song(path: Path, duration: float = 12.0) -> Path:
    sr = 22050
    samples = np.zeros(int(sr * duration), dtype=np.float32)
    for index in range(int(duration / 0.5)):
        start = int(index * 0.5 * sr)
        count = int(0.05 * sr)
        t = np.arange(count) / sr
        samples[start : start + count] += 0.8 * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 40)
        samples[start : start + count] += 0.5 * np.sin(2 * np.pi * 120 * t) * np.exp(-t * 25)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(np.int16(np.clip(samples, -1, 1) * 32767).tobytes())
    return path


def test_sanitize_word() -> None:
    assert style_gym_edits.sanitize_word(" discipline! ") == "DISCIPLINE"
    assert style_gym_edits.sanitize_word("no pain, no gain") == "NO PAIN NO GAIN"
    assert style_gym_edits.sanitize_word("") == "DISCIPLINE"
    assert style_gym_edits.sanitize_word(None) == "DISCIPLINE"
    assert len(style_gym_edits.sanitize_word("x" * 80)) == 20


def test_build_plan_is_lenient_and_uses_beats() -> None:
    # The worker pre-check calls build_plan with no words, no song and no options.
    fallback = style_gym_edits.build_plan([], 4.0)
    assert fallback["style"] == "gym-edits"
    assert fallback["dur"] == 4.0
    assert fallback["word"] == "DISCIPLINE"
    assert fallback["word_color"] == "#DE171A"
    assert fallback["bpm"] == 120.0
    assert len(fallback["shots"]) >= 4
    assert fallback["shots"][0]["at"] == 0.0
    assert fallback["shots"][-1]["end"] == 4.0
    device_types = [device["type"] for device in fallback["devices"]]
    assert device_types[0] == "title"
    assert device_types[-1] == "outro"
    assert "flicker" in device_types

    # With real beats and options the cuts land on the beat grid.
    plan = style_gym_edits.build_plan(
        [],
        4.0,
        song_meta=_song_meta(),
        options={"word": "grind"},
        source_duration=6.0,
    )
    assert plan["word"] == "GRIND"
    assert plan["bpm"] == 120.0
    assert plan["song_start"] == 0.0
    assert plan["beat_period"] == 0.5
    assert plan["shots"][0]["at"] == 0.0
    assert plan["shots"][0]["end"] == 1.0
    starts = [shot["at"] for shot in plan["shots"]]
    for start in starts[1:]:
        assert abs(start * 2 - round(start * 2)) < 0.01, start
    for shot in plan["shots"]:
        assert shot["end"] > shot["at"]
        assert shot["src"] >= 0.0
        assert shot["src"] + shot["duration"] <= 6.2
    assert plan == style_gym_edits.build_plan(
        [], 4.0, song_meta=_song_meta(), options={"word": "grind"}, source_duration=6.0
    )

    # When no downbeat leaves room for 4 s, the song starts near the end.
    late_meta = {
        "duration_seconds": 12.0,
        "bpm": 120.0,
        "beats": [8.0 + i * 0.5 for i in range(8)],
        "downbeats": [8.0, 10.0],
    }
    late = style_gym_edits.build_plan([], 4.0, song_meta=late_meta)
    assert late["song_start"] == 7.95
    assert late["grid"][0] == 0.0


def test_plan_short_clip() -> None:
    short = style_gym_edits.build_plan([], 1.0)
    assert short["dur"] == 1.0
    assert len(short["shots"]) >= 1
    assert short["shots"][-1]["end"] == 1.0
    with pytest.raises(style_kit.StylePlanError):
        style_gym_edits.build_plan([], 0.0)


def test_render_requires_song(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.write_bytes(b"not used")
    with pytest.raises(style_kit.StyleRenderError, match="song you own"):
        style_gym_edits.render_clip(
            source,
            tmp_path / "out.mp4",
            words=[],
            duration=4.0,
            start_seconds=0.0,
            width=540,
            height=960,
            has_audio=False,
            settings=_settings(),
            music_path=None,
        )


def test_song_beat_analysis_used_by_gym(tmp_path: Path) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for the beat analysis test")
    song = _make_click_song(tmp_path / "song.wav")
    meta = audio_beats.analyze_song(song, ffmpeg_binary=TEST_FFMPEG)
    assert 117.0 <= meta["bpm"] <= 123.0
    assert len(meta["beats"]) >= 8
    plan = style_gym_edits.build_plan([], 4.0, song_meta=meta, options={"word": "focus"})
    assert plan["word"] == "FOCUS"
    assert 0.9 <= plan["shots"][0]["end"] <= 1.5


@pytest.mark.skipif(
    os.environ.get("RUN_GYM_RENDER") != "1",
    reason="set RUN_GYM_RENDER=1 to run the live Gym Edits preview render",
)
def test_render_live_preview(tmp_path: Path) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for Gym Edits render tests")
    settings = _settings()
    source = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    song = _make_click_song(tmp_path / "song.wav")
    meta = audio_beats.analyze_song(song, ffmpeg_binary=TEST_FFMPEG)
    output = tmp_path / "gym.mp4"
    result = style_gym_edits.render_clip(
        source,
        output,
        words=[],
        duration=4.0,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=False,
        settings=settings,
        music_path=song,
        song_meta=meta,
        options={"word": "DISCIPLINE"},
    )
    assert output.is_file() and output.stat().st_size > 20_000
    assert (result["width"], result["height"]) == (540, 960)
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["plan"]["style"] == "gym-edits"
    assert result["plan"]["word"] == "DISCIPLINE"
    assert any(device["type"] == "title" for device in result["plan"]["devices"])

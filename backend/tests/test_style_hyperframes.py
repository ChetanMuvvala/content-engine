from __future__ import annotations

import os

import pytest

from app.core.config import Settings
from app.services import style_engines, style_hyperframes, style_kit
from tests.helpers import TEST_FFMPEG, TEST_FFPROBE, ffmpeg_available, make_video

SAMPLE_WORDS = [
    {"word": "Make", "start": 0.30, "end": 0.55},
    {"word": "money", "start": 0.75, "end": 1.05},
    {"word": "online", "start": 1.15, "end": 1.55},
    {"word": "with", "start": 1.85, "end": 2.05},
    {"word": "simple", "start": 2.20, "end": 2.55},
    {"word": "tools", "start": 2.70, "end": 3.05},
    {"word": "today", "start": 3.20, "end": 3.55},
]


def _settings() -> Settings:
    return Settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


def test_plan_groups_captions_and_keyword_card() -> None:
    plan = style_hyperframes.build_plan(SAMPLE_WORDS, 4.0)
    assert plan["dur"] == 4.0
    assert plan["style"] == "hyperframes"
    assert plan["theme"]["accent"] == "#d7ff3f"
    assert 1.2 <= plan["punchOn"] <= 2.4
    assert plan["groups"]
    assert len(plan["cards"]) == 1

    first = plan["groups"][0]
    assert first["on"] == 0.3
    assert first["off"] > first["on"]
    words = [entry for line in first["lines"] for entry in line]
    assert words[0][0] == "Make"
    assert len(words) <= 4
    assert any(len(entry) == 3 and entry[2] is True for entry in words)
    for line in first["lines"]:
        assert 1 <= len(line) <= 2

    card = plan["cards"][0]
    assert card["on"] == plan["punchOn"]
    assert card["off"] == 4.0
    assert card["kicker"] == "ONE IDEA"
    assert 1 <= len(card["headline"]) <= 2
    assert any(len(entry) == 2 and entry[1] is True for entry in card["headline"])
    assert len(card["meter"]) == 3

    # Each caption group ends before the next group starts.
    for current, following in zip(plan["groups"], plan["groups"][1:]):
        assert current["off"] <= following["on"] + 0.001
        assert current["off"] > current["on"]


def test_plan_is_deterministic_and_clips_words() -> None:
    first = style_hyperframes.build_plan(SAMPLE_WORDS, 4.0)
    second = style_hyperframes.build_plan(SAMPLE_WORDS, 4.0)
    assert first == second

    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "Hello,", "start": 4.2, "end": 4.5},
        {"word": "world!", "start": 4.6, "end": 4.9},
        {"word": "later", "start": 9.0, "end": 9.3},
        {"word": "", "start": 4.5, "end": 4.6},
    ]
    plan = style_hyperframes.build_plan(words, 2.0, clip_start=4.0)
    shown = [
        entry[0]
        for group in plan["groups"]
        for line in group["lines"]
        for entry in line
    ]
    assert shown == ["Hello,", "world!"]
    assert "before" not in str(plan) and "later" not in str(plan)


def test_plan_short_clip_has_no_card() -> None:
    short = style_hyperframes.build_plan(SAMPLE_WORDS[:2], 1.2)
    assert short["dur"] == 1.2
    assert short["cards"] == []
    assert short["groups"]


def test_plan_requires_words_and_length() -> None:
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_hyperframes.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_hyperframes.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_hyperframes.build_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )


def test_engine_is_dispatched() -> None:
    assert style_engines.engine_available("hyperframes") is True
    plan = style_engines.build_plan("hyperframes", SAMPLE_WORDS, 4.0)
    assert plan["style"] == "hyperframes"


def test_render_live_preview(tmp_path) -> None:
    if os.environ.get("RUN_HYPERFRAMES_STYLE_RENDER") != "1":
        pytest.skip("Set RUN_HYPERFRAMES_STYLE_RENDER=1 for the live render test")
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for HyperFrames style render tests")
    settings = _settings()
    if not style_kit.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for render tests")

    source = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    output = tmp_path / "preview.mp4"
    result = style_hyperframes.render_clip(
        source,
        output,
        words=SAMPLE_WORDS,
        duration=4.0,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=True,
        settings=settings,
    )
    assert output.is_file() and output.stat().st_size > 20_000
    assert (result["width"], result["height"]) == (540, 960)
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["plan"]["style"] == "hyperframes"

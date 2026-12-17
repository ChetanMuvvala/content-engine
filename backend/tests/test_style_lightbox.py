from __future__ import annotations

import pytest

from app.core.config import Settings
from app.services import style_kit, style_lightbox
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    ffmpeg_available,
    make_video,
)

SAMPLE_WORDS = [
    {"word": "Make", "start": 0.30, "end": 0.55},
    {"word": "money", "start": 0.75, "end": 1.05},
    {"word": "online", "start": 1.15, "end": 1.55},
    {"word": "with", "start": 1.85, "end": 2.05},
    {"word": "simple", "start": 2.20, "end": 2.55},
    {"word": "tools", "start": 2.70, "end": 3.05},
    {"word": "today", "start": 3.20, "end": 3.55},
]


def test_plan_captions_scene_and_object() -> None:
    plan = style_lightbox.build_plan(SAMPLE_WORDS, 4.0)

    assert plan["style"] == "lightbox"
    assert plan["dur"] == 4.0
    assert [cap["w"] for cap in plan["caps"]] == ["Make money", "today"]
    for cap in plan["caps"]:
        assert cap["e"] > cap["s"]
        assert cap["e"] <= 4.0

    scene = plan["scene"]
    assert scene is not None
    assert scene["s"] == 1.15
    assert scene["e"] == 3.2
    assert scene["inn"] == "circle"
    assert scene["out"] == "blur"
    assert scene["ground"] == "spot"
    assert scene["object"] == "bulb"
    assert scene["keyword"] == "simple"
    assert scene["italic"]["text"] == "online"
    assert scene["bold"]["text"] == "with tools"
    assert scene["label"]["text"] == "simple"
    assert scene["s"] <= scene["onAt"] < scene["e"]
    assert scene["italic"]["t"] >= scene["s"]
    assert scene["label"]["t"] >= scene["s"]
    assert plan["hidden"] == [[1.15, 3.2]]

    # Captions that would start under the scene are dropped from the plan.
    assert all(
        not (scene["s"] - 0.02 <= cap["s"] < scene["e"] - 0.02)
        for cap in plan["caps"]
    )


def test_plan_is_deterministic_and_strips_punctuation() -> None:
    words = [
        {"word": "Hello,", "start": 0.2, "end": 0.5},
        {"word": "world!", "start": 0.6, "end": 0.9},
        {"word": "we", "start": 1.2, "end": 1.35},
        {"word": "ship", "start": 1.4, "end": 1.7},
        {"word": "fast.", "start": 1.8, "end": 2.1},
    ]
    first = style_lightbox.build_plan(words, 3.0)
    second = style_lightbox.build_plan(words, 3.0)
    assert first == second
    all_caps = [cap["w"] for caps_dict in [
        style_lightbox._build_captions(
            style_kit.clean_words(words, clip_start=0.0, duration=3.0), 3.0
        )
    ] for cap in caps_dict]
    assert all_caps == ["Hello", "world", "we ship", "fast"]
    assert all(
        not cap["w"].endswith((".", ",", "!", "?")) for cap in first["caps"]
    )


def test_plan_picks_stopwatch_for_time_words() -> None:
    words = [
        {"word": "Wait", "start": 0.2, "end": 0.45},
        {"word": "five", "start": 0.6, "end": 0.85},
        {"word": "minutes", "start": 1.2, "end": 1.55},
        {"word": "every", "start": 1.7, "end": 1.95},
        {"word": "morning", "start": 2.1, "end": 2.5},
    ]
    plan = style_lightbox.build_plan(words, 4.0)
    assert plan["scene"] is not None
    assert plan["scene"]["object"] == "stopwatch"


def test_plan_short_clip_has_no_scene() -> None:
    words = [
        {"word": "Quick", "start": 0.1, "end": 0.35},
        {"word": "test", "start": 0.45, "end": 0.8},
    ]
    plan = style_lightbox.build_plan(words, 1.2)
    assert plan["dur"] == 1.2
    assert plan["scene"] is None
    assert plan["hidden"] == []
    assert plan["caps"]


def test_plan_rejects_bad_input() -> None:
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_lightbox.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_lightbox.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_lightbox.build_plan(
            [{"word": "later", "start": 9.0, "end": 9.4}], 4.0
        )


def test_plan_respects_clip_start_and_long_clips() -> None:
    shifted = [
        {"word": "before", "start": 0.2, "end": 0.4},
        {"word": "Show", "start": 5.2, "end": 5.5},
        {"word": "the", "start": 5.6, "end": 5.75},
        {"word": "result", "start": 5.8, "end": 6.1},
    ]
    plan = style_lightbox.build_plan(shifted, 2.5, clip_start=5.0)
    all_words = " ".join(cap["w"] for cap in plan["caps"])
    assert "before" not in all_words
    assert "Show" in all_words
    assert all(0.0 <= cap["s"] < cap["e"] <= 2.5 for cap in plan["caps"])

    many = [
        {"word": f"word{index}", "start": index * 0.45, "end": index * 0.45 + 0.35}
        for index in range(80)
    ]
    long_plan = style_lightbox.build_plan(many, 36.0)
    assert long_plan["dur"] == 36.0
    assert long_plan["scene"] is not None
    assert long_plan["scene"]["e"] - long_plan["scene"]["s"] >= 1.0
    assert all(len(cap["w"].split()) <= 2 for cap in long_plan["caps"])


def _live_settings() -> Settings:
    return Settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


@pytest.mark.skipif(
    not ffmpeg_available(), reason="FFmpeg is needed for Lightbox render tests"
)
def test_render_real_lightbox_preview(tmp_path) -> None:
    settings = _live_settings()
    if not style_kit.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for Lightbox render tests")

    source = make_video(
        tmp_path / "speech.mp4",
        duration=6.0,
        width=360,
        height=640,
        audio="speech",
    )
    output = tmp_path / "lightbox.mp4"
    result = style_lightbox.render_clip(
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
    assert output.is_file()
    assert result["width"] == 540
    assert result["height"] == 960
    assert 3.5 <= result["duration_seconds"] <= 4.3
    assert result["has_audio"] is True
    assert result["size_bytes"] > 20_000
    assert result["plan"]["scene"] is not None

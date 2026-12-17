from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services import style_cortex, style_kit
from tests.conftest import make_settings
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


def test_plan_builds_open_and_talk_scenes() -> None:
    plan = style_cortex.build_plan(SAMPLE_WORDS, 4.0)

    assert plan["style"] == "cortex"
    assert plan["dur"] == 4.0
    assert plan["word"] == "MONEY"
    assert [scene["type"] for scene in plan["scenes"]] == ["open", "face"]
    open_scene, talk_scene = plan["scenes"]
    assert open_scene["t0"] == 0.0
    assert 2.4 <= open_scene["t1"] <= 3.1
    assert talk_scene["t0"] == open_scene["t1"]
    assert talk_scene["t1"] == 4.0
    assert open_scene["objects"] == plan["objects"]
    assert len(plan["objects"]) == 3
    assert set(plan["objects"]) <= set(style_cortex.OBJECT_NAMES)

    neon = plan["neon"]
    assert neon is not None
    assert neon["text"] == "MONEY"
    assert neon["small"] == "make"
    assert neon["t0"] < neon["t1"] == open_scene["t1"]

    assert plan["captions"]
    for on, off, words in plan["captions"]:
        assert 0.0 <= on < off <= 4.0
        assert 1 <= len(words) <= 3
        for text, style in words:
            assert text
            assert style in {"s", "m", "b"}
        assert on >= open_scene["t1"]
    caption_words = [w[0] for entry in plan["captions"] for w in entry[2]]
    assert "tools" in caption_words and "today" in caption_words

    glitches = plan["glitches"]
    assert any(abs(g[0] - outer_t1) <= 0.1 for g in glitches for outer_t1 in [open_scene["t1"]])
    assert all(0.0 <= g[0] < g[1] <= 4.0 for g in glitches)


def test_plan_is_deterministic_and_json_serializable() -> None:
    first = style_cortex.build_plan(SAMPLE_WORDS, 4.0)
    second = style_cortex.build_plan(SAMPLE_WORDS, 4.0)
    assert first == second
    assert json.loads(json.dumps(first)) == first


def test_plan_short_clip_has_talk_only() -> None:
    plan = style_cortex.build_plan(SAMPLE_WORDS[:3], 1.5)
    assert [scene["type"] for scene in plan["scenes"]] == ["face"]
    assert plan["scenes"][0]["t0"] == 0.0
    assert plan["scenes"][0]["t1"] == 1.5
    assert plan["neon"] is None
    assert plan["captions"]
    assert plan["glitches"] == []


def test_plan_requires_words_and_valid_duration() -> None:
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_cortex.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_cortex.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_cortex.build_plan([{"word": "later", "start": 8.0, "end": 8.5}], 4.0)


def test_plan_uses_clip_relative_words() -> None:
    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "Hello", "start": 4.2, "end": 4.6},
        {"word": "secret", "start": 4.8, "end": 5.1},
        {"word": "world", "start": 5.2, "end": 5.5},
        {"word": "far", "start": 9.0, "end": 9.3},
    ]
    plan = style_cortex.build_plan(words, 3.0, clip_start=4.0)
    dumped = json.dumps(plan)
    assert "before" not in dumped and "far" not in dumped
    assert plan["word"] in {"HELLO", "SECRET", "WORLD"}
    for entry in plan["captions"]:
        assert 0.0 <= entry[0] < entry[1] <= 3.0


def test_plan_captions_fallback_when_words_end_before_split() -> None:
    words = [
        {"word": "one", "start": 0.2, "end": 0.5},
        {"word": "two", "start": 0.7, "end": 1.0},
        {"word": "three", "start": 1.2, "end": 1.5},
    ]
    plan = style_cortex.build_plan(words, 4.0)
    split = plan["scenes"][0]["t1"]
    assert plan["scenes"][0]["type"] == "open"
    assert plan["captions"]
    first = plan["captions"][0]
    assert first[0] >= split - 0.01
    assert first[1] <= 4.0
    assert {w[0] for w in first[2]} <= {"one", "two", "three"}


def test_plan_long_clip_breaks_captions_into_groups() -> None:
    words = []
    for index in range(60):
        start = index * 0.4 + 0.1
        words.append({"word": f"word{index}", "start": start, "end": start + 0.3})
    plan = style_cortex.build_plan(words, 24.0)
    split = plan["scenes"][0]["t1"]
    assert 2.4 <= split <= 3.1
    assert len(plan["captions"]) >= 8
    previous_off = split
    for on, off, group in plan["captions"]:
        assert on >= split
        assert on < off <= 24.0
        assert 1 <= len(group) <= 3
        assert on >= previous_off - 0.01
        previous_off = off
        assert any(style == "b" for _, style in group)


def test_plan_never_emits_invalid_scene_times() -> None:
    for duration in (0.3, 1.0, 1.9, 2.0, 2.4, 3.0, 3.4, 4.0, 5.5):
        words = [
            {"word": f"w{i}", "start": i * 0.25, "end": i * 0.25 + 0.2}
            for i in range(int(duration * 4) + 2)
        ]
        plan = style_cortex.build_plan(words, duration)
        scenes = plan["scenes"]
        assert scenes[0]["t0"] == 0.0
        assert scenes[-1]["t1"] == pytest.approx(duration)
        for left, right in zip(scenes, scenes[1:]):
            assert left["t1"] == pytest.approx(right["t0"])
        for scene in scenes:
            assert scene["t0"] < scene["t1"]


@pytest.mark.skipif(
    os.environ.get("CORTEX_LIVE_RENDER") != "1",
    reason="set CORTEX_LIVE_RENDER=1 to run the real Cortex frame render",
)
def test_worker_style_cortex_real_render(tmp_path: Path) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for the Cortex render test")
    clip = make_video(tmp_path / "clip.mp4", duration=4.0, width=360, height=640, audio="speech")
    settings: Settings = make_settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )
    output = tmp_path / "cortex.mp4"
    result = style_cortex.render_clip(
        clip,
        output,
        words=SAMPLE_WORDS,
        duration=4.0,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=True,
        settings=settings,
    )
    assert result["width"] == 540
    assert result["height"] == 960
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["size_bytes"] > 20_000
    assert output.read_bytes()[4:8] == b"ftyp"

from __future__ import annotations

import json
import os

import pytest

from app.services import style_eclipse, style_kit
from tests.conftest import make_settings

SAMPLE_WORDS = [
    {"word": "Make", "start": 0.30, "end": 0.55},
    {"word": "money", "start": 0.75, "end": 1.05},
    {"word": "online", "start": 1.15, "end": 1.55},
    {"word": "with", "start": 1.85, "end": 2.05},
    {"word": "simple", "start": 2.20, "end": 2.55},
    {"word": "tools", "start": 2.70, "end": 3.05},
    {"word": "today", "start": 3.20, "end": 3.55},
]


def test_plan_is_deterministic_and_contiguous() -> None:
    plan = style_eclipse.build_plan(SAMPLE_WORDS, 4.0)
    again = style_eclipse.build_plan(SAMPLE_WORDS, 4.0)
    assert plan == again
    assert style_eclipse.STYLE_ID == "eclipse"
    assert plan["dur"] == 4.0
    assert plan["vo"] == 0.0
    assert plan["red"] == "#d30d0f"
    assert plan["name"] == "Eclipse"

    scenes = plan["scenes"]
    assert [scene["id"] for scene in scenes] == ["poster1", "face", "poster3"]
    assert scenes[0]["t0"] == 0.0
    assert scenes[-1]["t1"] == 4.0
    for previous, current in zip(scenes, scenes[1:]):
        assert previous["t1"] == current["t0"]

    assert scenes[0]["world"] == "light"
    assert scenes[1]["world"] == "dark"
    assert scenes[1]["face"] == {"base": 0}
    assert scenes[2]["world"] == "light"
    # The face mask is part of the plan and applies to the cut-out scene.
    assert "radial-gradient" in plan["faceMask"]
    # The last poster carries the red eclipse ending.
    assert scenes[2]["groundKf"]
    assert any(layer["k"] == "eclipse" for layer in scenes[2]["layers"])

    # JSON serializable for the preview plan column.
    json.dumps(plan)


def test_plan_words_land_on_their_spoken_time_with_one_red_keyword() -> None:
    plan = style_eclipse.build_plan(SAMPLE_WORDS, 4.0)
    scenes = plan["scenes"]
    for scene in scenes:
        assert scene["type"], scene["id"]
        for block in scene["type"]:
            assert block["on"] == scene["t0"]
            assert block["off"] == scene["t1"]
            lines = block["lines"]
            red_lines = [line for line in lines if line.get("color") == "#d30d0f"]
            assert len(red_lines) == 1
            assert red_lines[0]["words"]
            all_words = [word for line in lines for word in line["words"]]
            assert all(scene["t0"] <= word[1] <= scene["t1"] for word in all_words)

    first_words = [
        word[0]
        for block in scenes[0]["type"]
        for line in block["lines"]
        for word in line["words"]
    ]
    assert "Make" in first_words
    assert first_words.count("money") == 1
    money_line = next(
        line
        for block in scenes[0]["type"]
        for line in block["lines"]
        if line.get("color") == "#d30d0f"
    )
    assert money_line["words"][0][0] == "money"
    assert money_line["words"][0][1] == 0.75

    face_words = [
        word[0]
        for block in scenes[1]["type"]
        for line in block["lines"]
        for word in line["words"]
    ]
    assert "online" in face_words
    assert "with" in face_words
    assert "simple" in face_words

    # Kit art names exist on disk in the kit zip; the chosen names come from
    # the kit's art list.
    for scene in scenes:
        for layer in scene["layers"]:
            if layer["k"] == "img":
                assert layer["src"] in style_eclipse.KIT_ART


def test_plan_cleans_words_outside_the_clip() -> None:
    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "Hello,", "start": 4.2, "end": 4.6},
        {"word": "world!", "start": 4.8, "end": 5.1},
        {"word": "", "start": 4.5, "end": 4.6},
        {"word": "bad", "start": "x", "end": 5.0},
        {"word": "later", "start": 9.0, "end": 9.3},
    ]
    plan = style_eclipse.build_plan(words, 3.0, clip_start=4.0)
    dumped = json.dumps(plan)
    assert "before" not in dumped
    assert "later" not in dumped
    shown = [
        word[0]
        for scene in plan["scenes"]
        for block in scene["type"]
        for line in block["lines"]
        for word in line["words"]
    ]
    assert "Hello," in shown
    assert "world!" in shown


def test_plan_short_and_long_clips() -> None:
    short = style_eclipse.build_plan(SAMPLE_WORDS[:2], 1.2)
    assert short["dur"] == 1.2
    assert len(short["scenes"]) == 1
    assert short["scenes"][0]["id"] == "face"
    assert short["scenes"][0]["t1"] == 1.2

    medium = style_eclipse.build_plan(SAMPLE_WORDS, 2.6)
    assert [scene["id"] for scene in medium["scenes"]] == ["face", "poster2"]
    assert medium["scenes"][0]["t0"] == 0.0
    assert medium["scenes"][-1]["t1"] == 2.6

    many = []
    for index in range(80):
        start = index * 0.45
        many.append({"word": f"word{index}", "start": start, "end": start + 0.35})
    long_plan = style_eclipse.build_plan(many, 36.0)
    assert long_plan["dur"] == 36.0
    assert len(long_plan["scenes"]) == 3
    assert long_plan["scenes"][-1]["t1"] == 36.0


def test_plan_requires_words_and_length() -> None:
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_eclipse.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_eclipse.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_eclipse.build_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )


def test_live_render_matches_the_preview_canvas(tmp_path) -> None:
    if os.getenv("RUN_STYLE_RENDER_TESTS") != "1":
        pytest.skip("Set RUN_STYLE_RENDER_TESTS=1 to run live style renders")
    from tests.helpers import ffmpeg_available, make_video

    settings = make_settings(
        ffmpeg_binary="/tmp/static-ffmpeg/ffmpeg",
        ffprobe_binary="/tmp/static-ffmpeg/ffprobe",
        transcription_enabled=False,
        embeddings_enabled=False,
    )
    if not ffmpeg_available() or not style_kit.renderer_available(settings):
        pytest.skip("FFmpeg and the HyperFrames renderer are needed for this test")
    source = make_video(
        tmp_path / "source.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    output = tmp_path / "eclipse.mp4"
    result = style_eclipse.render_clip(
        source,
        output,
        words=SAMPLE_WORDS,
        duration=1.2,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=True,
        settings=settings,
    )
    assert (result["width"], result["height"]) == (540, 960)
    assert 1.0 <= result["duration_seconds"] <= 1.4
    assert result["has_audio"] is True
    assert output.stat().st_size > 20_000
    assert result["plan"]["dur"] == 1.2

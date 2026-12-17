from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services import style_amethyst, style_kit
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


def _settings() -> Settings:
    return Settings(
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


def test_plan_builds_lavender_posters_with_one_display_word() -> None:
    plan = style_amethyst.build_plan(SAMPLE_WORDS, 4.0)

    assert plan["dur"] == 4.0
    assert plan["vo"] == 0.0
    assert plan["endWhite"] < plan["dur"]
    assert len(plan["scenes"]) == 3
    assert plan["scenes"][0]["t0"] == 0.0
    assert plan["scenes"][-1]["t1"] == 4.0
    for index, scene in enumerate(plan["scenes"]):
        assert scene["id"] == f"poster{index + 1}"
        assert scene["world"] == "lilac"
        assert scene["t1"] > scene["t0"]
        if index:
            assert scene["t0"] == plan["scenes"][index - 1]["t1"]
        assert scene["grid"]["y"]
        assert scene["layers"]
        glass = [layer for layer in scene["layers"] if layer["k"] == "img"]
        assert len(glass) == 1
        assert glass[0]["x"] == 540
        assert glass[0]["w"] >= 700
        assert scene["layers"][0]["k"] == "glow"
        petal = [layer for layer in scene["layers"] if layer["k"] == "petal"]
        assert len(petal) == 1
        block = scene["type"][0]
        serif = [line for line in block["lines"] if line["k"] == "serif"]
        assert len(serif) == 1
        display, shown_at = serif[0]["words"][0]
        assert display == display.upper()
        assert display == scene["display"]
        assert scene["t0"] <= shown_at < scene["t1"]
        assert serif[0]["size"] >= 120
        for line in block["lines"]:
            for _text, at, *_rest in line["words"]:
                assert scene["t0"] <= at < scene["t1"]
        assert block["y"] <= 470

    displays = [scene["display"] for scene in plan["scenes"]]
    assert "MONEY" in displays
    # One glass object per poster, and colors stay in the glass library.
    objects = [scene["object"] for scene in plan["scenes"]]
    assert all(
        name in {"gem", "crystal", "crown", "queen", "play", "card", "link", "zero", "cursor", "timeline", "rook_black"}
        for name in objects
    )

    # JSON-serializable and deterministic.
    dumped = json.dumps(plan, sort_keys=True)
    assert json.loads(dumped) == plan
    assert json.dumps(style_amethyst.build_plan(SAMPLE_WORDS, 4.0), sort_keys=True) == dumped


def test_plan_objects_and_word_cleanup() -> None:
    cases = [
        ("Make money online", "zero"),
        ("Get free templates", "zero"),
        ("Use a credit card", "card"),
        ("Meet the queen", "queen"),
        ("Become a king", "crown"),
        ("The premium quality look", "gem"),
        ("Your idea will work", "crystal"),
        ("Watch this video now", "play"),
        ("Click the link", "cursor"),
        ("Open the website", "link"),
        ("Save time every day", "timeline"),
        ("Tell your audience", "queen"),
        ("Count the stars", "gem"),
    ]
    for text, expected in cases:
        tokens = [style_kit.token(part) for part in text.split()]
        assert style_amethyst._pick_object(tokens) == expected, text

    # Avoid repeating the same glass object on back-to-back posters.
    assert style_amethyst._pick_object(["money", "cash"], avoid="zero") == "card"
    assert style_amethyst._pick_object(["money", "cash"], avoid="card") == "zero"

    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "  Money, ", "start": 4.2, "end": 4.6},
        {"word": "moves!", "start": 4.8, "end": 5.1},
        {"word": "far", "start": 9.0, "end": 9.3},
        {"word": "", "start": 4.5, "end": 4.6},
        {"word": "bad", "start": "x", "end": 5.0},
    ]
    plan = style_amethyst.build_plan(words, 3.0, clip_start=4.0)
    all_words = []
    for scene in plan["scenes"]:
        for block in scene["type"]:
            for line in block["lines"]:
                for entry in line["words"]:
                    all_words.append(entry[0])
    assert "MONEY" in all_words
    assert "moves" in [text.lower() for text in all_words]
    assert "before" not in str(plan) and "far" not in str(plan)
    assert 0.0 <= plan["scenes"][0]["type"][0]["lines"][-1]["words"][0][1] < 3.0


def test_plan_errors_and_short_clips() -> None:
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_amethyst.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_amethyst.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_amethyst.build_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )

    short = style_amethyst.build_plan(SAMPLE_WORDS[:2], 1.2)
    assert short["dur"] == 1.2
    assert len(short["scenes"]) == 1
    assert short["scenes"][0]["t1"] == 1.2
    assert short["scenes"][0]["display"]

    medium = style_amethyst.build_plan(SAMPLE_WORDS[:4], 2.4)
    assert len(medium["scenes"]) == 2
    assert medium["scenes"][-1]["t1"] == 2.4


def test_render_real_amethyst_preview(tmp_path: Path) -> None:
    settings = _settings()
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for the Amethyst render test")
    if not style_kit.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for the Amethyst render test")

    source = make_video(
        tmp_path / "speech.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    output = tmp_path / "amethyst.mp4"
    progress: list[int] = []
    result = style_amethyst.render_clip(
        source,
        output,
        words=SAMPLE_WORDS,
        duration=4.0,
        start_seconds=0.0,
        width=540,
        height=960,
        has_audio=True,
        settings=settings,
        progress_callback=progress.append,
    )

    assert progress, "render should report progress"
    assert result["width"] == 540
    assert result["height"] == 960
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["size_bytes"] > 20_000
    assert output.is_file()
    assert result["plan"]["dur"] == 4.0
    assert len(result["plan"]["scenes"]) == 3

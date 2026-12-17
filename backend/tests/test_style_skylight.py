from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services import media, style_kit, style_skylight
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


def test_plan_builds_aroll_and_paper_graph() -> None:
    plan = style_skylight.build_plan(SAMPLE_WORDS, 4.0)

    assert style_skylight.STYLE_ID == "skylight"
    assert plan["style"] == "skylight"
    assert plan["dur"] == 4.0
    assert plan["palette"]["bright"] == "#2a5cff"

    scenes = plan["scenes"]
    assert [scene["type"] for scene in scenes] == ["aroll", "line"]
    aroll, paper = scenes
    assert aroll["s"] == 0.0
    assert aroll["e"] == pytest.approx(1.85)
    assert aroll["in"] == "focus"
    assert paper["s"] == aroll["e"]
    assert paper["e"] == 4.0
    assert paper["in"] == "pan"
    assert paper["box"] == style_skylight.PAPER_BOX
    assert paper["draw_start"] > paper["s"]
    assert paper["draw_dur"] >= 0.6

    points = paper["pts"]
    assert len(points) == 5
    assert [point[0] for point in points] == [0.0, 0.28, 0.52, 0.72, 1.0]
    values = [point[1] for point in points]
    assert all(0.0 < value < 1.0 for value in values)
    assert values == sorted(values)

    pages = plan["captions"]
    assert len(pages) == 2
    first, second = pages
    assert first["pos"] == "aroll"
    assert first["ink"] == "light"
    assert first["keyword"] == "money"
    assert [word["w"] for word in first["thin"]] == ["make"]
    assert [word["w"] for word in first["bold"]] == ["money", "online"]
    assert [word["fx"] for word in first["bold"]] == ["glitch", "bigblur"]
    assert first["tail"] == []
    assert first["s"] == pytest.approx(0.26)
    assert first["e"] <= aroll["e"]
    assert [word["t"] for word in first["thin"] + first["bold"]] == [0.3, 0.75, 1.15]

    assert second["pos"] == "top"
    assert second["ink"] == "dark"
    assert second["keyword"] == "simple"
    assert [word["w"] for word in second["thin"]] == ["with"]
    assert [word["w"] for word in second["bold"]] == ["simple", "tools"]
    assert [word["fx"] for word in second["bold"]] == ["glitch", "bigblur"]
    assert [word["w"] for word in second["tail"]] == ["today"]
    assert second["s"] == pytest.approx(1.85)
    assert second["e"] <= 4.0
    assert [word["t"] for word in second["thin"] + second["bold"] + second["tail"]] == [
        1.85,
        2.2,
        2.7,
        3.2,
    ]

    # Every spoken word appears exactly once, in order, across the caption tiers.
    displayed = [
        word["w"]
        for page in pages
        for word in page["thin"] + page["bold"] + page["tail"]
    ]
    assert displayed == ["make", "money", "online", "with", "simple", "tools", "today"]
    # No caption crosses the hard cut.
    assert all(word["t"] < aroll["e"] for word in first["thin"] + first["bold"])
    assert all(word["t"] >= paper["s"] for word in second["bold"] + second["tail"])


def test_plan_is_deterministic_and_json_safe() -> None:
    first = style_skylight.build_plan(SAMPLE_WORDS, 4.0)
    second = style_skylight.build_plan(SAMPLE_WORDS, 4.0)
    assert first == second
    assert json.loads(json.dumps(first)) == first


def test_plan_short_clip_has_no_paper_scene() -> None:
    plan = style_skylight.build_plan(SAMPLE_WORDS[:2], 1.2)
    assert [scene["type"] for scene in plan["scenes"]] == ["aroll"]
    assert plan["scenes"][0]["e"] == 1.2
    assert plan["captions"]
    assert all(page["pos"] == "aroll" for page in plan["captions"])


def test_plan_requires_words_and_valid_duration() -> None:
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_skylight.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_skylight.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_skylight.build_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )


def test_plan_cleans_words_for_clip_start_and_marks_keyword_at_end() -> None:
    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "  Hello, ", "start": 4.2, "end": 4.6},
        {"word": "world!", "start": 4.8, "end": 5.1},
        {"word": "far", "start": 9.0, "end": 9.3},
        {"word": "", "start": 4.5, "end": 4.6},
        {"word": "bad", "start": "x", "end": 5.0},
    ]
    plan = style_skylight.build_plan(words, 3.0, clip_start=4.0)
    displayed = [
        word["w"]
        for page in plan["captions"]
        for word in page["thin"] + page["bold"] + page["tail"]
    ]
    assert displayed == ["hello,", "world!"]
    assert "before" not in json.dumps(plan)
    assert "far" not in json.dumps(plan)
    timings = [
        word["t"]
        for page in plan["captions"]
        for word in page["thin"] + page["bold"] + page["tail"]
    ]
    assert timings[0] == pytest.approx(0.2)

    # A short keyword at the end of three words joins the previous word, and
    # the keyword itself gets the glitch effect.
    last_keyword = style_skylight.build_plan(
        [
            {"word": "go", "start": 0.2, "end": 0.4},
            {"word": "to", "start": 0.5, "end": 0.7},
            {"word": "profit", "start": 0.8, "end": 1.1},
        ],
        2.0,
    )
    page = last_keyword["captions"][0]
    assert page["keyword"] == "profit"
    assert page["thin"] == [{"w": "go", "t": 0.2}]
    assert [word["w"] for word in page["bold"]] == ["to", "profit"]
    assert [word["fx"] for word in page["bold"]] == ["bigblur", "glitch"]


def test_index_html_scales_without_cdn() -> None:
    plan = style_skylight.build_plan(SAMPLE_WORDS, 4.0)
    portrait = style_skylight._build_index_html(plan, width=540, height=960)
    assert 'data-composition-id="main"' in portrait
    assert 'data-width="540"' in portrait
    assert 'data-height="960"' in portrait
    assert "transform:scale(0.500000)" in portrait
    assert 'data-composition-id="main"' in portrait and "assets/premium.js" in portrait
    assert "assets/vendor/gsap.min.js" in portrait
    assert "cdn" not in portrait.lower()
    assert "http://" not in portrait and "https://" not in portrait
    assert 'data-fx="line"' in portrait
    assert 'data-wfx="glitch"' in portrait
    assert 'class="cap lit' in portrait
    assert 'class="cap ctr"' in portrait

    landscape = style_skylight._build_index_html(plan, width=960, height=540)
    assert 'data-width="960"' in landscape and 'data-height="540"' in landscape
    assert "transform:scale(0.281250)" in landscape

    square = style_skylight._build_index_html(plan, width=540, height=540)
    assert 'data-width="540"' in square and 'data-height="540"' in square
    assert "transform:scale(0.281250)" in square


def test_render_clip_live(tmp_path: Path) -> None:
    settings = _settings()
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for Skylight render tests")
    if not style_kit.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for Skylight render tests")

    clip = make_video(
        tmp_path / "speech.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    output = tmp_path / "skylight.mp4"
    progress: list[int] = []
    result = style_skylight.render_clip(
        clip,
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

    assert output.is_file()
    probed = media.probe_video(output, ffprobe_binary=TEST_FFPROBE)
    assert (probed["width"], probed["height"]) == (540, 960)
    assert 3.5 <= float(probed["duration_seconds"]) <= 4.2
    assert probed["has_audio"] is True
    assert output.stat().st_size > 20_000
    assert result["width"] == 540 and result["height"] == 960
    assert result["has_audio"] is True
    assert result["plan"]["style"] == "skylight"
    assert len(result["plan"]["scenes"]) == 2
    assert 25 in progress and 95 in progress

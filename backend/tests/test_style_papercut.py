from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import Settings
from app.services import style_kit, style_papercut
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


def _worker_settings(test_database_url: str) -> Settings:
    return make_settings(
        database_url=test_database_url,
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        transcription_enabled=False,
        embeddings_enabled=False,
    )


def test_plan_cuts_between_talk_and_cards_and_ends_on_a_card() -> None:
    plan = style_papercut.build_plan(SAMPLE_WORDS, 4.0)

    assert plan["style"] == "papercut"
    assert plan["dur"] == 4.0
    assert plan["red"] == "#D22836"
    kinds = [shot["kind"] for shot in plan["shots"]]
    assert kinds == ["talk", "paper", "talk", "grid"]
    assert plan["shots"][0]["framing"] == "wide"
    assert plan["shots"][2]["framing"] == "close"

    previous_off = 0.0
    for shot in plan["shots"]:
        assert shot["off"] > shot["on"]
        assert abs(shot["on"] - previous_off) < 1e-6
        previous_off = shot["off"]
        for word in shot["words"]:
            assert shot["on"] <= word["at"] < shot["off"]
            assert word["to"] > word["at"]
            assert word["to"] <= shot["off"] + 1e-6
            assert word["size"] > 0
            assert word["font"] in ("PCH", "PCHand")
        if shot["kind"] in ("paper", "grid"):
            keywords = [word for word in shot["words"] if word["role"] == "keyword"]
            assert len(keywords) == 1
            assert keywords[0]["color"] == "#D22836"
            assert shot["keyword"] == keywords[0]["text"]
            assert shot["words"], "cards must never be empty"
        else:
            assert shot["keyword"] is None
    assert plan["shots"][-1]["off"] == 4.0
    assert plan["shots"][-1]["kind"] in ("paper", "grid")

    # Cards use the kit's reveal effects and fonts.
    paper_words = [w for w in plan["shots"][1]["words"]]
    assert all(w["font"] == "PCHand" and w["fx"] == "bardark" for w in paper_words)
    grid_words = plan["shots"][3]["words"]
    assert all(w["fx"] == "flick" and w["font"] == "PCH" for w in grid_words)

    # Deterministic and JSON serializable for storage in preview.plan.
    again = style_papercut.build_plan(SAMPLE_WORDS, 4.0)
    assert again == plan
    json.dumps(plan)


def test_plan_cards_pick_up_spoken_words_and_red_keyword() -> None:
    plan = style_papercut.build_plan(SAMPLE_WORDS, 4.0)
    paper = plan["shots"][1]
    assert [word["text"] for word in paper["words"]] == ["online", "with"]
    assert paper["on"] == 1.15
    assert paper["off"] == 2.2
    # The first spoken word is shown on its word start.
    assert paper["words"][0]["at"] == 1.19
    assert paper["words"][1]["at"] == 1.85
    # The keyword is the most meaningful word.
    assert paper["keyword"] == "online"

    # A card with a single word keeps it as the large red hand-lettered word.
    short = style_papercut.build_plan(SAMPLE_WORDS[:1], 4.0)
    grid = short["shots"][-1]
    assert grid["kind"] == "grid"
    assert len(grid["words"]) == 1
    assert grid["words"][0]["color"] == "#D22836"


def test_plan_short_and_long_clips() -> None:
    for duration, expected in [
        (0.9, ["grid"]),
        (1.2, ["talk", "grid"]),
        (2.5, ["talk", "paper", "grid"]),
        (4.0, ["talk", "paper", "talk", "grid"]),
    ]:
        plan = style_papercut.build_plan(SAMPLE_WORDS, duration)
        assert [shot["kind"] for shot in plan["shots"]] == expected
        assert plan["dur"] == duration
        assert plan["shots"][-1]["off"] == duration
        assert all(shot["off"] > shot["on"] for shot in plan["shots"])

    many = []
    for index in range(120):
        start = index * 0.3
        many.append({"word": f"word{index}", "start": start, "end": start + 0.22})
    long_plan = style_papercut.build_plan(many, 20.0)
    assert long_plan["dur"] == 20.0
    assert long_plan["shots"][-1]["kind"] == "grid"
    assert all(
        len(shot["words"]) <= 3
        for shot in long_plan["shots"]
        if shot["kind"] != "talk"
    )
    assert len(long_plan["shots"]) == 4


def test_plan_requires_words_inside_the_range() -> None:
    with pytest.raises(style_kit.StylePlanError, match="too short"):
        style_papercut.build_plan(SAMPLE_WORDS, 0.1)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_papercut.build_plan([], 4.0)
    with pytest.raises(style_kit.StylePlanError, match="no transcript words"):
        style_papercut.build_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )
    # Words only in the clip range are used when clip_start is set.
    plan = style_papercut.build_plan(
        [
            {"word": "before", "start": 3.5, "end": 3.9},
            {"word": "hello", "start": 4.3, "end": 4.6},
            {"word": "world", "start": 4.9, "end": 5.2},
        ],
        3.0,
        clip_start=4.0,
    )
    text = json.dumps(plan)
    assert "before" not in text
    assert "hello" in text


def test_plan_reuses_talk_words_when_a_card_has_no_words() -> None:
    words = [
        {"word": "Start", "start": 0.2, "end": 0.5},
        {"word": "strong", "start": 0.6, "end": 0.9},
    ]
    plan = style_papercut.build_plan(words, 4.0)
    final = plan["shots"][-1]
    assert final["kind"] == "grid"
    assert final["reused"] is True
    assert [word["text"] for word in final["words"]] == ["Start", "strong"]
    assert final["keyword"] in {"Start", "strong"}
    # Reused words still appear inside the card at spaced times.
    ats = [word["at"] for word in final["words"]]
    assert ats == sorted(ats)
    assert ats[0] >= final["on"]
    assert all(at < final["off"] for at in ats)


def test_html_layout_for_portrait_and_landscape() -> None:
    plan = style_papercut.build_plan(SAMPLE_WORDS, 4.0)
    portrait = style_papercut._build_html(plan, width=540, height=960)
    assert 'data-composition-id="main"' in portrait
    assert 'data-width="540" data-height="960"' in portrait
    assert "top: 328px" in portrait
    assert "scale(0.281250)" in portrait
    assert "assets/papercut.js" in portrait
    assert "assets/vendor/gsap.min.js" in portrait

    landscape = style_papercut._build_html(plan, width=960, height=540)
    assert 'data-width="960" data-height="540"' in landscape
    assert "top: 0px" in landscape
    assert "scale(0.500000)" in landscape
    assert "data-media-start=" in landscape
    assert "PC_IMPACTS" in landscape


def test_worker_renders_real_papercut_preview(tmp_path: Path, test_database_url: str) -> None:
    settings = _worker_settings(test_database_url)
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for Papercut render tests")
    if not style_kit.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for Papercut render tests")

    clip = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    output = tmp_path / "papercut.mp4"
    result = style_papercut.render_clip(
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
    assert output.is_file()
    assert result["width"] == 540
    assert result["height"] == 960
    assert 3.5 <= result["duration_seconds"] <= 4.2
    assert result["has_audio"] is True
    assert result["size_bytes"] > 20_000
    assert result["plan"]["style"] == "papercut"
    assert result["plan"]["shots"][-1]["kind"] == "grid"
    assert output.read_bytes()[4:8] == b"ftyp"

from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.services import graphite
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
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


def _worker_settings(test_database_url: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": test_database_url,
        "ffmpeg_binary": TEST_FFMPEG,
        "ffprobe_binary": TEST_FFPROBE,
        "job_backoff_seconds": 0.0,
        "worker_poll_interval": 0.05,
        "transcription_enabled": False,
        "embeddings_enabled": False,
    }
    values.update(overrides)
    return make_settings(**values)


def _upload_via_api(
    client: TestClient,
    storage: InMemoryStorage,
    headers: dict[str, str],
    project_id: str,
    *,
    filename: str,
    data: bytes,
) -> str:
    created = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": filename, "size_bytes": len(data), "mime_type": "video/mp4"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    storage.objects[body["upload"]["storage_key"]] = data
    completed = client.post(
        f"/api/v1/footage/{body['asset']['id']}/complete", headers=headers
    )
    assert completed.status_code == 200, completed.text
    return body["asset"]["id"]


def _insert_words(
    database_url: str,
    user_id: object,
    footage_id: str,
    words: list[dict],
) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            """
            insert into public.transcript_segments
              (user_id, footage_id, segment_index, start_seconds, end_seconds, text, words)
            values (%s, %s, 0, 0.0, 4.0, %s, %s::jsonb)
            """,
            (
                user_id,
                footage_id,
                " ".join(word["word"] for word in words),
                Jsonb(words),
            ),
        )


def test_preview_canvas_picks_orientation() -> None:
    assert graphite.preview_canvas(1080, 1920) == (540, 960)
    assert graphite.preview_canvas(1920, 1080) == (960, 540)
    assert graphite.preview_canvas(1000, 1000) == (540, 540)
    assert graphite.preview_canvas(None, None) == (540, 960)


def test_plan_splits_talk_captions_and_graph_card() -> None:
    plan = graphite.build_graphite_plan(SAMPLE_WORDS, 4.0)

    assert plan["dur"] == 4.0
    assert plan["labels"]["tag"] == ["$$$", "PRICE"]
    assert len(plan["caps"]) == 1
    assert len(plan["cards"]) == 1

    caption = plan["caps"][0]
    assert caption["on"] == 0.3
    assert caption["off"] == 1.85
    words = [word for line in caption["lines"] for word in line]
    assert [word[0] for word in words] == ["Make", "money", "online"]
    assert len(caption["lines"]) == 2
    accent = [word for word in words if len(word) == 3]
    assert accent == [["money", 0.75, "R"]]

    card = plan["cards"][0]
    assert card["on"] == 1.85
    assert card["off"] == 4.0
    assert card["obj"] == "tag"
    assert [word[0] for word in card["title"]] == ["with", "simple", "tools"]
    assert card["subStyle"] == "hand"
    assert [word[0] for word in card["sub"]] == ["today"]
    assert card["title"][0][1] == 1.85
    assert card["sub"][0][1] == 3.2

    # No caption crosses into the card shot.
    assert all(word[1] < card["on"] for word in words)


def test_plan_objects_and_word_cleanup() -> None:
    cases = [
        ("Get free templates now", "free"),
        ("This costs ten dollars today", "tag"),
        ("The video got many views", "phone"),
        ("Wake up at six in the morning", "clock"),
        ("Plan the next thirty days", "calendar"),
        ("Build an app with ai tools", "tiles"),
        ("Look into her eyes", "eyes"),
        ("We talk about anything else", "card"),
    ]
    for text, expected in cases:
        tokens = [graphite._token(part) for part in text.split()]
        assert graphite._pick_object(tokens) == expected, text

    words = [
        {"word": "before", "start": 0.1, "end": 0.4},
        {"word": "  Hello, ", "start": 4.2, "end": 4.6},
        {"word": "world!", "start": 4.8, "end": 5.1},
        {"word": "far", "start": 9.0, "end": 9.3},
        {"word": "", "start": 4.5, "end": 4.6},
        {"word": "bad", "start": "x", "end": 5.0},
    ]
    plan = graphite.build_graphite_plan(words, 3.0, clip_start=4.0)
    caption_words = [
        word
        for caption in plan["caps"]
        for line in caption["lines"]
        for word in line
    ]
    assert [word[0] for word in caption_words] == ["Hello,", "world!"]
    assert caption_words[0][1] == 0.2
    assert "before" not in str(plan) and "far" not in str(plan)

    # A red script accent is used for non-money highlight words.
    plan2 = graphite.build_graphite_plan(
        [
            {"word": "Simple", "start": 0.2, "end": 0.5},
            {"word": "story", "start": 0.6, "end": 1.0},
        ],
        2.0,
    )
    accents = [
        word
        for caption in plan2["caps"]
        for line in caption["lines"]
        for word in line
        if len(word) == 3
    ]
    assert accents and accents[0][2] == "r"


def test_plan_requires_words() -> None:
    with pytest.raises(graphite.GraphitePlanError, match="no transcript words"):
        graphite.build_graphite_plan([], 4.0)
    with pytest.raises(graphite.GraphitePlanError, match="too short"):
        graphite.build_graphite_plan(SAMPLE_WORDS, 0.1)

    # Words that exist only outside the preview range are not enough.
    with pytest.raises(graphite.GraphitePlanError, match="no transcript words"):
        graphite.build_graphite_plan(
            [{"word": "later", "start": 8.0, "end": 8.5}], 4.0
        )


def test_plan_short_and_long_clips() -> None:
    short = graphite.build_graphite_plan(SAMPLE_WORDS[:2], 1.2)
    assert short["dur"] == 1.2
    assert short["cards"] == []
    assert short["caps"]

    many = []
    for index in range(80):
        start = index * 0.45
        many.append({"word": f"word{index}", "start": start, "end": start + 0.35})
    long_plan = graphite.build_graphite_plan(many, 36.0)
    assert long_plan["dur"] == 36.0
    assert len(long_plan["cards"]) >= 8
    assert len(long_plan["caps"]) >= 8
    for card in long_plan["cards"]:
        assert card["off"] > card["on"]
        assert card["obj"] in {
            "card",
            "tag",
            "free",
            "phone",
            "clock",
            "calendar",
            "tiles",
            "eyes",
        }
    for caption in long_plan["caps"]:
        assert caption["off"] > caption["on"]
        assert len(caption["lines"]) <= 3
        for line in caption["lines"]:
            assert 1 <= len(line) <= 2


def test_style_preview_api_validation_and_duplicate(
    storage_client, create_auth_user, test_database_url, tmp_path
) -> None:
    client, storage = storage_client
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Graphite API"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "preview.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_via_api(
        client,
        storage,
        headers,
        project_id,
        filename="preview.mp4",
        data=video_path.read_bytes(),
    )

    # Not ready until ingest runs.
    not_ready = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert not_ready.status_code == 409
    assert not_ready.json()["error"]["code"] == "footage_not_ready"

    settings = _worker_settings(test_database_url)
    asyncio.run(run_queue(settings, storage))
    ready_asset = client.get(f"/api/v1/footage/{footage_id}", headers=headers).json()
    assert ready_asset["status"] == "ready"

    # No transcript words yet.
    no_words = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert no_words.status_code == 409
    assert no_words.json()["error"]["code"] == "transcript_required"

    _insert_words(test_database_url, user_id, footage_id, SAMPLE_WORDS)

    # Music-only styles need a user song before a preview.
    unbuilt = client.post(
        "/api/v1/styles/gym-edits/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert unbuilt.status_code == 409
    assert unbuilt.json()["error"]["code"] == "song_required"

    unknown = client.post(
        "/api/v1/styles/nope/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "style_not_found"

    missing_footage = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": "00000000-0000-0000-0000-000000000000"},
        headers=headers,
    )
    assert missing_footage.status_code == 404
    assert missing_footage.json()["error"]["code"] == "footage_not_found"

    created = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    body = created.json()
    assert body["preview"]["status"] == "queued"
    assert body["preview"]["style_id"] == "graphite"
    assert body["preview"]["footage_id"] == footage_id
    assert body["preview"]["job_id"] == body["job"]["id"]
    assert body["job"]["kind"] == "render_style_preview"
    preview_id = body["preview"]["id"]

    # Asking again while the job is active returns the same preview and job.
    duplicate = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert duplicate.status_code == 202
    assert duplicate.json()["preview"]["id"] == preview_id
    assert duplicate.json()["job"]["id"] == body["job"]["id"]

    fetched = client.get(f"/api/v1/style-previews/{preview_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "queued"
    assert fetched.json()["job"]["id"] == body["job"]["id"]

    not_ready_video = client.get(
        f"/api/v1/style-previews/{preview_id}/video",
        headers=headers,
        follow_redirects=False,
    )
    assert not_ready_video.status_code == 404
    assert not_ready_video.json()["error"]["code"] == "preview_not_ready"

    assert client.get(f"/api/v1/style-previews/{preview_id}").status_code == 401
    other_user, other_token = create_auth_user()
    hidden = client.get(
        f"/api/v1/style-previews/{preview_id}",
        headers=auth_headers(other_token),
    )
    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "style_preview_not_found"

    # Simulate a ready preview to test the media redirect without a render.
    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute(
            "update public.style_previews set status = 'ready' where id = %s",
            (preview_id,),
        )
    video = client.get(
        f"/api/v1/style-previews/{preview_id}/video",
        headers=headers,
        follow_redirects=False,
    )
    assert video.status_code == 307
    assert video.headers["location"].startswith("https://storage.test/download/")


def test_worker_renders_real_graphite_preview(
    storage_client, create_auth_user, test_database_url, tmp_path
) -> None:
    settings = _worker_settings(test_database_url)
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for Graphite render tests")
    if not graphite.renderer_available(settings):
        pytest.skip("HyperFrames CLI and Chromium are needed for Graphite render tests")

    client, storage = storage_client
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Graphite render"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "speech.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_via_api(
        client,
        storage,
        headers,
        project_id,
        filename="speech.mp4",
        data=video_path.read_bytes(),
    )
    asyncio.run(run_queue(settings, storage))
    _insert_words(test_database_url, user_id, footage_id, SAMPLE_WORDS)

    created = client.post(
        "/api/v1/styles/graphite/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    preview_id = created.json()["preview"]["id"]
    job_id = created.json()["job"]["id"]

    processed = asyncio.run(run_queue(settings, storage))
    assert processed == 1

    preview = client.get(f"/api/v1/style-previews/{preview_id}", headers=headers).json()
    assert preview["status"] == "ready", preview.get("error")
    assert preview["progress"] == 100
    assert preview["job"]["status"] == "succeeded"
    assert preview["width"] == 540
    assert preview["height"] == 960
    assert 3.5 <= float(preview["duration_seconds"]) <= 4.2
    assert preview["plan"]["dur"] == 4.0
    assert len(preview["plan"]["cards"]) == 1
    assert len(preview["plan"]["caps"]) == 1
    assert preview["storage_key"].endswith(f"/{footage_id}/graphite.mp4")
    assert preview["storage_key"] in storage.objects
    data = storage.objects[preview["storage_key"]]
    assert data[4:8] == b"ftyp"
    assert len(data) > 20_000

    # The muxed preview has a real video track with audio from the source.
    out_path = tmp_path / "rendered.mp4"
    out_path.write_bytes(data)
    from app.services import media

    probed = media.probe_video(out_path, ffprobe_binary=TEST_FFPROBE)
    assert (probed["width"], probed["height"]) == (540, 960)
    assert probed["has_audio"] is True

    video = client.get(
        f"/api/v1/style-previews/{preview_id}/video",
        headers=headers,
        follow_redirects=False,
    )
    assert video.status_code == 307
    assert preview["storage_key"] in video.headers["location"]

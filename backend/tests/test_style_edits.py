from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.services import style_edit, style_engines, style_kit
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)
from tests.test_style_songs import _make_click_song


def _words() -> list[dict]:
    words: list[dict] = []
    t = 0.2
    for index in range(60):
        words.append(
            {"word": f"word{index}", "start": round(t, 2), "end": round(t + 0.25, 2)}
        )
        t += 0.38
    return words


def test_full_style_plans_cover_the_whole_clip() -> None:
    words = _words()
    duration = 12.0

    papercut = style_engines.build_plan("papercut", words, duration, full=True)
    assert len(papercut["shots"]) >= 5
    assert len(style_engines.build_plan("papercut", words, 4.0)["shots"]) == 4

    skylight = style_engines.build_plan("skylight", words, duration, full=True)
    assert len(skylight["scenes"]) >= 4
    assert {scene["type"] for scene in skylight["scenes"]} == {"aroll", "line"}
    assert len(style_engines.build_plan("skylight", words, 4.0)["scenes"]) == 2

    eclipse = style_engines.build_plan("eclipse", words, duration, full=True)
    assert len(eclipse["scenes"]) >= 4
    assert eclipse["scenes"][-1]["id"].startswith("poster")
    assert len(style_engines.build_plan("eclipse", words, 4.0)["scenes"]) == 3

    lightbox = style_engines.build_plan("lightbox", words, duration, full=True)
    assert len(lightbox["scenes"]) >= 2
    assert len(lightbox["hidden"]) == len(lightbox["scenes"])
    preview_lightbox = style_engines.build_plan("lightbox", words, 4.0)
    assert preview_lightbox["scene"] is not None
    assert len(preview_lightbox["scenes"]) == 1

    amethyst = style_engines.build_plan("amethyst", words, duration, full=True)
    assert len(amethyst["scenes"]) >= 4
    assert len(style_engines.build_plan("amethyst", words, 4.0)["scenes"]) <= 3

    cortex = style_engines.build_plan("cortex", words, duration, full=True)
    assert cortex["dur"] == duration
    assert len(cortex["scenes"]) == 2
    assert cortex["scenes"][1]["t1"] == duration

    hyperframes = style_engines.build_plan(
        "hyperframes", words, duration, full=True
    )
    assert len(hyperframes["cards"]) >= 3
    assert hyperframes["cards"][-1]["off"] == duration
    assert len(style_engines.build_plan("hyperframes", words, 4.0)["cards"]) == 1

    graphite = style_engines.build_plan("graphite", words, duration, full=True)
    assert graphite["dur"] == duration

    song = {
        "beats": [index * 0.5 for index in range(40)],
        "downbeats": [index * 2.0 for index in range(10)],
        "bpm": 120.0,
        "duration_seconds": 20.0,
    }
    gym = style_engines.build_plan("gym-edits", [], duration, full=True, song_meta=song)
    assert len(gym["shots"]) >= 10
    vlog = style_engines.build_plan(
        "vlog-edits", [], duration, full=True, song_meta=song, options={"place": "LISBON"}
    )
    assert vlog["dur"] == duration


def test_cleanup_cuts_and_word_remap() -> None:
    words = [
        {"word": "Make", "start": 0.2, "end": 0.5},
        {"word": "money", "start": 0.7, "end": 1.0},
        {"word": "um", "start": 1.2, "end": 1.35},
        {"word": "online", "start": 1.5, "end": 1.8},
        {"word": "today", "start": 3.9, "end": 4.3},
    ]
    plan = style_edit.build_cleanup(
        __import__("uuid").uuid4(),
        4.8,
        words,
    )
    assert plan["cuts"]
    assert plan["removed_seconds"] > 0.8
    kept = style_edit.keep_ranges(plan["cuts"], 4.8)
    assert sum(end - start for start, end in kept) == pytest.approx(plan["kept_seconds"], abs=0.01)
    mapped = style_edit.remap_words(words, kept, plan["kept_seconds"])
    tokens = [word["word"] for word in mapped]
    assert "money" in tokens
    assert "online" in tokens
    assert tokens.index("money") < tokens.index("online") < tokens.index("today")
    assert all(0.0 <= word["start"] < word["end"] <= plan["kept_seconds"] + 0.001 for word in mapped)


def test_edit_canvas_matches_source_shape() -> None:
    assert style_edit.edit_canvas(1080, 1920) == (1080, 1920)
    assert style_edit.edit_canvas(1920, 1080) == (1920, 1080)
    assert style_edit.edit_canvas(1080, 1080) == (1080, 1080)
    assert style_edit.edit_canvas(None, None) == (1080, 1920)


def test_mix_music_bed_under_voice(tmp_path) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for music mixing")
    video = make_video(
        tmp_path / "voice.mp4", duration=3.0, width=320, height=240, audio="speech"
    )
    song = _make_click_song(tmp_path / "song.wav", seconds=8.0)
    output = tmp_path / "mixed.mp4"
    style_edit.mix_music_bed(
        video,
        output,
        music_path=song,
        duration=3.0,
        song_start=0.5,
        ffmpeg_binary=TEST_FFMPEG,
        voice_present=True,
    )
    assert output.is_file() and output.stat().st_size > 1000
    facts = __import__("app.services.media", fromlist=["probe_video"]).probe_video(
        output, ffprobe_binary=TEST_FFPROBE
    )
    assert facts["has_audio"] is True
    assert 2.8 <= float(facts["duration_seconds"]) <= 3.2

    silent = tmp_path / "silent.mp4"
    style_edit.mix_music_bed(
        video,
        silent,
        music_path=song,
        duration=3.0,
        ffmpeg_binary=TEST_FFMPEG,
        voice_present=False,
    )
    assert silent.is_file() and silent.stat().st_size > 1000


@pytest.fixture
def edit_client(test_database_url: str):
    from app.main import create_app

    app = create_app(
        make_settings(
            database_url=test_database_url,
            api_public_url="http://localhost:8000",
            frontend_url="http://localhost:3000",
            ffmpeg_binary=TEST_FFMPEG,
            ffprobe_binary=TEST_FFPROBE,
            transcription_enabled=False,
            embeddings_enabled=False,
        )
    )
    storage = InMemoryStorage()
    with TestClient(app) as test_client:
        app.state.storage = storage
        yield test_client, storage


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


def _upload_video(
    client: TestClient,
    storage: InMemoryStorage,
    headers: dict[str, str],
    project_id: str,
    path: Path,
) -> str:
    data = path.read_bytes()
    created = client.post(
        f"/api/v1/projects/{project_id}/uploads",
        json={"filename": path.name, "size_bytes": len(data), "mime_type": "video/mp4"},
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


def _upload_song(
    client: TestClient,
    storage: InMemoryStorage,
    headers: dict[str, str],
    path: Path,
) -> str:
    data = path.read_bytes()
    created = client.post(
        "/api/v1/style-songs",
        json={"filename": path.name, "size_bytes": len(data), "mime_type": "audio/wav"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    storage.objects[body["upload"]["storage_key"]] = data
    completed = client.post(
        f"/api/v1/style-songs/{body['song']['id']}/complete", headers=headers
    )
    assert completed.status_code == 200, completed.text
    return body["song"]["id"]


def _insert_words(database_url: str, user_id: object, footage_id: str, words: list[dict]) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            """
            insert into public.transcript_segments
              (user_id, footage_id, segment_index, start_seconds, end_seconds, text, words)
            values (%s, %s, 0, 0.0, 6.0, %s, %s::jsonb)
            """,
            (
                user_id,
                footage_id,
                " ".join(word["word"] for word in words),
                Jsonb(words),
            ),
        )


def _speech_words() -> list[dict]:
    return [
        {"word": "Make", "start": 0.3, "end": 0.6},
        {"word": "money", "start": 0.8, "end": 1.1},
        {"word": "online", "start": 1.3, "end": 1.7},
        {"word": "um", "start": 2.0, "end": 2.2},
        {"word": "with", "start": 4.0, "end": 4.3},
        {"word": "tools", "start": 4.5, "end": 4.8},
    ]


def test_style_edit_rules_list_and_video(
    edit_client, create_auth_user, tmp_path, test_database_url, monkeypatch
) -> None:
    client, storage = edit_client
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Full edits"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_video(client, storage, headers, project_id, video_path)
    settings = _worker_settings(test_database_url)
    asyncio.run(run_queue(settings, storage))
    assert client.get(f"/api/v1/footage/{footage_id}", headers=headers).json()["status"] == "ready"

    # Talking-head edits need transcript words before dead-space cuts.
    missing = client.post(
        "/api/v1/styles/papercut/edits",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert missing.status_code == 409
    assert missing.json()["error"]["code"] == "transcript_required"

    _insert_words(test_database_url, user_id, footage_id, _speech_words())

    # Music-only edits need a song you own.
    no_song = client.post(
        "/api/v1/styles/gym-edits/edits",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert no_song.status_code == 409
    assert no_song.json()["error"]["code"] == "song_required"

    created = client.post(
        "/api/v1/styles/papercut/edits",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    body = created.json()
    edit = body["edit"]
    assert edit["style_id"] == "papercut"
    assert edit["status"] == "queued"
    assert edit["title"] == "Papercut edit"
    assert edit["cut_dead_space"] is True
    assert body["job"]["kind"] == "render_style_edit"

    listed = client.get(
        f"/api/v1/style-edits?project_id={project_id}", headers=headers
    )
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == edit["id"]

    detail = client.get(f"/api/v1/style-edits/{edit['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["job"]["kind"] == "render_style_edit"

    not_ready = client.get(
        f"/api/v1/style-edits/{edit['id']}/video", headers=headers, follow_redirects=False
    )
    assert not_ready.status_code == 404

    # Another user cannot read the edit.
    _, other_token = create_auth_user()
    other_headers = auth_headers(other_token)
    assert client.get(f"/api/v1/style-edits/{edit['id']}", headers=other_headers).status_code == 404

    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute(
            "update public.style_edits set status = 'ready', storage_key = %s, "
            "duration_seconds = 3.4, width = 1080, height = 1920 where id = %s",
            (f"projects/{project_id}/style-edits/{edit['id']}/papercut.mp4", edit["id"]),
        )
    video = client.get(
        f"/api/v1/style-edits/{edit['id']}/video", headers=headers, follow_redirects=False
    )
    assert video.status_code == 307
    assert "storage.test/download/" in video.headers["location"]

    if ffmpeg_available():
        song_id = _upload_song(
            client, storage, headers, _make_click_song(tmp_path / "beat.wav")
        )
        gym = client.post(
            "/api/v1/styles/gym-edits/edits",
            json={
                "footage_id": footage_id,
                "song_id": song_id,
                "cut_dead_space": False,
                "options": {"word": "DISCIPLINE"},
            },
            headers=headers,
        )
        assert gym.status_code == 202, gym.text

        monkeypatch.setattr(client.app.state.settings, "style_edit_max_seconds", 4.0)
        too_long = client.post(
            "/api/v1/styles/vlog-edits/edits",
            json={"footage_id": footage_id, "song_id": song_id},
            headers=headers,
        )
        assert too_long.status_code == 409
        assert too_long.json()["error"]["code"] == "edit_too_long"


def test_worker_full_edit_cuts_dead_space_and_ducks_music(
    edit_client, create_auth_user, tmp_path, test_database_url, monkeypatch
) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for the full edit worker test")
    client, storage = edit_client
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Worker full edit"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_video(client, storage, headers, project_id, video_path)
    settings = _worker_settings(test_database_url)
    asyncio.run(run_queue(settings, storage))
    _insert_words(test_database_url, user_id, footage_id, _speech_words())
    song_id = _upload_song(
        client, storage, headers, _make_click_song(tmp_path / "bed.wav")
    )
    created = client.post(
        "/api/v1/styles/papercut/edits",
        json={"footage_id": footage_id, "song_id": song_id},
        headers=headers,
    )
    assert created.status_code == 202, created.text
    edit_id = created.json()["edit"]["id"]

    captured: dict = {}

    def fake_render_clip(style_id, source, output, **kwargs):
        captured["style_id"] = style_id
        captured["source"] = Path(source)
        captured["kwargs"] = kwargs
        shutil.copyfile(source, output)
        return {
            "duration_seconds": kwargs["duration"],
            "width": kwargs["width"],
            "height": kwargs["height"],
            "plan": {"style": style_id, "dur": kwargs["duration"]},
            "size_bytes": output.stat().st_size,
        }

    monkeypatch.setattr(style_engines, "render_clip", fake_render_clip)
    processed = asyncio.run(run_queue(settings, storage))
    assert processed >= 1

    edit = client.get(f"/api/v1/style-edits/{edit_id}", headers=headers).json()
    assert edit["status"] == "ready", edit.get("error")
    assert edit["progress"] == 100
    assert (edit["width"], edit["height"]) == (1080, 1920)
    meta = edit["plan"]["edit_meta"]
    assert meta["cleanup"]["applied"] is True
    assert len(meta["cleanup"]["cuts"]) >= 1
    assert meta["cleanup"]["removed_seconds"] > 0.8
    assert meta["music"]["ducked"] is True

    kwargs = captured["kwargs"]
    assert captured["style_id"] == "papercut"
    assert kwargs["full"] is True
    assert kwargs["music_path"] is None
    assert 2.5 <= kwargs["duration"] < 5.9
    words = kwargs["words"]
    assert [word["word"] for word in words] == ["Make", "money", "online", "with", "tools"]
    assert kwargs["duration"] == pytest.approx(edit["duration_seconds"], abs=0.05)
    assert edit["storage_key"] in storage.objects
    assert storage.objects[edit["storage_key"]][4:8] == b"ftyp"

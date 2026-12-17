from __future__ import annotations

import asyncio
import os
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.services import audio_beats
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)


def _make_click_song(path: Path, *, bpm: float = 120.0, seconds: float = 12.0) -> Path:
    sample_rate = 22050
    samples = np.zeros(int(sample_rate * seconds), dtype=np.float32)
    period = 60.0 / bpm
    count = int(seconds / period)
    for index in range(count):
        start = int(index * period * sample_rate)
        length = int(0.05 * sample_rate)
        t = np.arange(length) / sample_rate
        samples[start : start + length] += (
            0.8 * np.sin(2 * np.pi * 880 * t) * np.exp(-t * 40)
            + 0.5 * np.sin(2 * np.pi * 120 * t) * np.exp(-t * 25)
        )
    samples += 0.02 * np.random.default_rng(7).standard_normal(samples.size)
    pcm = np.int16(np.clip(samples, -1, 1) * 32767)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())
    return path


@pytest.fixture
def music_client(test_database_url: str):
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


def _upload_song(
    client: TestClient,
    storage: InMemoryStorage,
    headers: dict[str, str],
    path: Path,
) -> str:
    data = path.read_bytes()
    created = client.post(
        "/api/v1/style-songs",
        json={
            "filename": path.name,
            "size_bytes": len(data),
            "mime_type": "audio/wav",
        },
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


def test_beat_analysis_finds_120_bpm(tmp_path, monkeypatch) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for beat analysis")
    song = _make_click_song(tmp_path / "click120.wav")
    result = audio_beats.analyze_song(song, ffmpeg_binary=TEST_FFMPEG)
    assert 115.0 <= result["bpm"] <= 125.0
    assert result["duration_seconds"] == pytest.approx(12.0, abs=0.2)
    assert len(result["beats"]) >= 20
    assert result["downbeats"] == result["beats"][::4]
    gaps = [b - a for a, b in zip(result["beats"], result["beats"][1:])]
    assert all(0.42 <= gap <= 0.6 for gap in gaps)


def test_song_upload_and_preview_rules(
    music_client, create_auth_user, tmp_path, test_database_url
) -> None:
    client, storage = music_client
    _, token = create_auth_user()
    headers = auth_headers(token)

    assert client.post("/api/v1/style-songs", json={}).status_code == 401
    bad = client.post(
        "/api/v1/style-songs",
        json={"filename": "song.txt", "size_bytes": 10},
        headers=headers,
    )
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "unsupported_song_type"

    project_id = client.post(
        "/api/v1/projects", json={"name": "Music styles"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_video(client, storage, headers, project_id, video_path)
    settings = _worker_settings(test_database_url)
    asyncio.run(run_queue(settings, storage))
    ready = client.get(f"/api/v1/footage/{footage_id}", headers=headers).json()
    assert ready["status"] == "ready"

    # Music-only styles do not need a transcript, but they do need a song.
    no_song = client.post(
        "/api/v1/styles/gym-edits/previews",
        json={"footage_id": footage_id},
        headers=headers,
    )
    assert no_song.status_code == 409
    assert no_song.json()["error"]["code"] == "song_required"

    missing_song = client.post(
        "/api/v1/styles/gym-edits/previews",
        json={
            "footage_id": footage_id,
            "song_id": "00000000-0000-0000-0000-000000000000",
        },
        headers=headers,
    )
    assert missing_song.status_code == 404
    assert missing_song.json()["error"]["code"] == "song_not_found"

    if ffmpeg_available():
        song_path = _make_click_song(tmp_path / "beat.wav")
        created = client.post(
            "/api/v1/style-songs",
            json={
                "filename": "beat.wav",
                "size_bytes": song_path.stat().st_size,
                "mime_type": "audio/wav",
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["song"]["status"] == "uploading"
        assert body["upload"]["method"] == "PUT"
        song_id = body["song"]["id"]

        # Missing upload object is rejected.
        missing = client.post(
            f"/api/v1/style-songs/{song_id}/complete", headers=headers
        )
        assert missing.status_code == 409
        assert missing.json()["error"]["code"] == "upload_missing"

        storage.objects[body["upload"]["storage_key"]] = song_path.read_bytes()
        completed = client.post(
            f"/api/v1/style-songs/{song_id}/complete", headers=headers
        )
        assert completed.status_code == 200, completed.text
        song = completed.json()
        assert song["status"] == "ready"
        assert 115.0 <= song["bpm"] <= 125.0
        assert len(song["beats"]) >= 20
        assert song["downbeats"]
        fetched = client.get(f"/api/v1/style-songs/{song_id}", headers=headers)
        assert fetched.status_code == 200
        assert fetched.json()["bpm"] == song["bpm"]

        # Another user cannot see the song or use it.
        _, other_token = create_auth_user()
        other_headers = auth_headers(other_token)
        hidden = client.get(f"/api/v1/style-songs/{song_id}", headers=other_headers)
        assert hidden.status_code == 404
        stolen = client.post(
            "/api/v1/styles/gym-edits/previews",
            json={"footage_id": footage_id, "song_id": song_id},
            headers=other_headers,
        )
        assert stolen.status_code in (404, 409)

        gym = client.post(
            "/api/v1/styles/gym-edits/previews",
            json={
                "footage_id": footage_id,
                "song_id": song_id,
                "options": {"word": "DISCIPLINE"},
            },
            headers=headers,
        )
        assert gym.status_code == 202, gym.text
        gym_body = gym.json()
        assert gym_body["preview"]["style_id"] == "gym-edits"
        assert gym_body["job"]["kind"] == "render_style_preview"

        vlog = client.post(
            "/api/v1/styles/vlog-edits/previews",
            json={
                "footage_id": footage_id,
                "song_id": song_id,
                "options": {"title": "ONE DAY|TWO WHEELS", "place": "LISBON"},
            },
            headers=headers,
        )
        assert vlog.status_code == 202, vlog.text

        bad_option = client.post(
            "/api/v1/styles/vlog-edits/previews",
            json={
                "footage_id": footage_id,
                "song_id": song_id,
                "options": {"unknown": "x"},
            },
            headers=headers,
        )
        assert bad_option.status_code == 422


@pytest.mark.skipif(
    os.environ.get("RUN_MUSIC_STYLE_RENDER") != "1",
    reason="set RUN_MUSIC_STYLE_RENDER=1 for the live Gym/Vlog preview render test",
)
def test_worker_renders_real_music_style_previews(
    music_client, create_auth_user, tmp_path, test_database_url
) -> None:
    if not ffmpeg_available():
        pytest.skip("FFmpeg is needed for music style render tests")
    client, storage = music_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Music render"}, headers=headers
    ).json()["id"]
    video_path = make_video(
        tmp_path / "clip.mp4", duration=6.0, width=360, height=640, audio="speech"
    )
    footage_id = _upload_video(client, storage, headers, project_id, video_path)
    settings = _worker_settings(test_database_url)
    asyncio.run(run_queue(settings, storage))
    song_id = _upload_song(
        client, storage, headers, _make_click_song(tmp_path / "beat.wav")
    )

    preview_ids: dict[str, str] = {}
    for style_id, options in (
        ("gym-edits", {"word": "DISCIPLINE"}),
        ("vlog-edits", {"title": "ONE DAY|TWO WHEELS", "place": "LISBON"}),
    ):
        created = client.post(
            f"/api/v1/styles/{style_id}/previews",
            json={"footage_id": footage_id, "song_id": song_id, "options": options},
            headers=headers,
        )
        assert created.status_code == 202, created.text
        preview_ids[style_id] = created.json()["preview"]["id"]

    processed = asyncio.run(run_queue(settings, storage))
    assert processed >= 2
    for style_id, preview_id in preview_ids.items():
        preview = client.get(
            f"/api/v1/style-previews/{preview_id}", headers=headers
        ).json()
        assert preview["status"] == "ready", preview.get("error")
        assert preview["progress"] == 100
        assert (preview["width"], preview["height"]) == (540, 960)
        assert 3.5 <= float(preview["duration_seconds"]) <= 4.2
        assert preview["storage_key"] in storage.objects
        data = storage.objects[preview["storage_key"]]
        assert data[4:8] == b"ftyp"
        assert len(data) > 20_000
        assert preview["plan"]["bpm"] > 0
        assert style_id in str(preview["plan"]).lower() or preview["plan"]

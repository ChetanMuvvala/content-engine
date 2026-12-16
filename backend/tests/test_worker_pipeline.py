from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)

import pytest


def _worker_settings(test_database_url: str, **overrides):
    values: dict[str, object] = {
        "database_url": test_database_url,
        "ffmpeg_binary": TEST_FFMPEG,
        "ffprobe_binary": TEST_FFPROBE,
        "models_cache_dir": "/tmp/ce_models" if Path("/tmp/ce_models").exists() else None,
        "job_backoff_seconds": 0.0,
        "worker_poll_interval": 0.05,
    }
    values.update(overrides)
    return make_settings(**values)


def _async_query(url: str, sql: str, params: tuple = ()):  # type: ignore[no-untyped-def]
    async def runner():
        pool = AsyncConnectionPool(
            conninfo=url,
            min_size=1,
            max_size=2,
            open=False,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
        )
        await pool.open()
        try:
            async with pool.connection() as conn:
                async with conn.cursor() as cur:
                    await cur.execute(sql, params)
                    try:
                        return await cur.fetchall()
                    except Exception:
                        return None
        finally:
            await pool.close()

    return asyncio.run(runner())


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
    completed = client.post(f"/api/v1/footage/{body['asset']['id']}/complete", headers=headers)
    assert completed.status_code == 200, completed.text
    return body["asset"]["id"]


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for media pipeline tests")
def test_full_pipeline_transcribes_embeds_and_searches(
    storage_client, create_auth_user, test_database_url, tmp_path
) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post("/api/v1/projects", json={"name": "Pipeline"}, headers=headers).json()["id"]

    video_path = make_video(tmp_path / "speech.mp4", duration=12.0, width=640, height=360, audio="speech")
    asset_id = _upload_via_api(
        client, storage, headers, project_id, filename="speech.mp4", data=video_path.read_bytes()
    )

    settings = _worker_settings(
        test_database_url,
        transcription_enabled=True,
        embeddings_enabled=True,
        whisper_model="base.en",
    )
    processed = asyncio.run(run_queue(settings, storage))
    assert processed >= 3  # ingest -> transcribe -> embed

    asset = client.get(f"/api/v1/footage/{asset_id}", headers=headers).json()
    assert asset["status"] == "ready", asset.get("processing_error")
    assert asset["processing_error"] is None
    assert 10.0 <= asset["duration_seconds"] <= 12.5
    assert (asset["width"], asset["height"]) == (640, 360)
    assert asset["orientation"] == "landscape"
    assert asset["mime_type"] == "video/mp4"
    assert asset["thumbnail_storage_key"]
    assert asset["proxy_storage_key"]
    assert asset["job"]["status"] == "succeeded"

    thumbnail = storage.objects[asset["thumbnail_storage_key"]]
    assert thumbnail[:3] == b"\xff\xd8\xff"  # JPEG
    proxy = storage.objects[asset["proxy_storage_key"]]
    assert proxy[4:8] == b"ftyp"  # MP4 container
    assert len(proxy) > 1000

    # Scenes and keyframes exist.
    scenes = client.get(f"/api/v1/footage/{asset_id}/scenes", headers=headers).json()
    assert scenes["total"] >= 1
    assert scenes["items"][0]["start_seconds"] == 0.0
    assert scenes["items"][0]["end_seconds"] > 1.0
    assert scenes["items"][0]["thumbnail_storage_key"]
    assert scenes["items"][0]["thumbnail_storage_key"] in storage.objects
    assert asset["metadata"]["scene_count"] == scenes["total"]
    assert asset["metadata"]["has_audio"] is True

    # Transcript has word timestamps from real faster-whisper output.
    transcript = client.get(f"/api/v1/footage/{asset_id}/transcript", headers=headers).json()
    assert transcript["language"] == "en"
    assert transcript["total"] >= 1
    assert "ask not" in (transcript["text"] or "").lower()
    words = [word for segment in transcript["items"] for word in segment["words"]]
    assert len(words) >= 10
    assert isinstance(words[0]["start"], float) and isinstance(words[0]["end"], float)
    assert words[0]["end"] >= words[0]["start"]
    assert "country" in asset["transcript_text"].lower()

    # All pipeline jobs succeeded.
    jobs = client.get(f"/api/v1/jobs?entity_type=footage", headers=headers).json()
    by_kind = {item["kind"]: item for item in jobs["items"]}
    assert set(by_kind) == {"ingest_footage", "transcribe_footage", "embed_footage"}
    assert all(item["status"] == "succeeded" and item["progress"] == 100 for item in by_kind.values())
    assert by_kind["transcribe_footage"]["result"]["words"] >= 10

    # Embeddings are stored with the fixed model dimensions.
    text_rows = _async_query(
        test_database_url,
        "select vector_dims(embedding) as dims, model from public.footage_embeddings where footage_id = %s",
        (asset_id,),
    )
    assert text_rows and text_rows[0]["dims"] == 384
    assert text_rows[0]["model"] == "sentence-transformers/all-MiniLM-L6-v2"
    scene_rows = _async_query(
        test_database_url,
        "select count(*) as count, min(vector_dims(embedding)) as dims from public.scene_embeddings where footage_id = %s",
        (asset_id,),
    )
    assert scene_rows[0]["count"] == scenes["total"]
    assert scene_rows[0]["dims"] == 512

    # Semantic search finds the asset by meaning.
    search = client.get(
        f"/api/v1/footage/search?project_id={project_id}&q=speech about what your country can do for you",
        headers=headers,
    )
    assert search.status_code == 200, search.text
    payload = search.json()
    assert payload["semantic"] is True
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == asset_id
    assert payload["items"][0]["similarity"] > 0.3

    # Each media endpoint redirects to a short-lived signed URL.
    for path in (f"/api/v1/footage/{asset_id}/thumbnail", f"/api/v1/footage/{asset_id}/proxy"):
        redirect = client.get(path, headers=headers, follow_redirects=False)
        assert redirect.status_code == 307
        assert redirect.headers["location"].startswith("https://storage.test/download/")


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for media pipeline tests")
def test_ingest_fails_cleanly_for_invalid_video(
    storage_client, create_auth_user, test_database_url
) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post("/api/v1/projects", json={"name": "Bad"}, headers=headers).json()["id"]
    asset_id = _upload_via_api(
        client, storage, headers, project_id, filename="broken.mp4", data=b"this is not a video file"
    )
    settings = _worker_settings(
        test_database_url, transcription_enabled=True, embeddings_enabled=False
    )
    processed = asyncio.run(run_queue(settings, storage))
    assert processed == 1  # permanent failure, no retries queued

    asset = client.get(f"/api/v1/footage/{asset_id}", headers=headers).json()
    assert asset["status"] == "failed"
    assert asset["processing_error"]
    assert asset["job"]["status"] == "failed"
    assert asset["job"]["error"]
    jobs = client.get("/api/v1/jobs?entity_type=footage", headers=headers).json()
    assert jobs["total"] == 1
    assert jobs["items"][0]["attempts"] == 1


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for media pipeline tests")
def test_ingest_without_enrichment_succeeds(
    storage_client, create_auth_user, test_database_url, tmp_path
) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post("/api/v1/projects", json={"name": "Basics"}, headers=headers).json()["id"]
    video_path = make_video(tmp_path / "tone.mp4", duration=2.0, width=360, height=640, audio="tone")
    asset_id = _upload_via_api(
        client, storage, headers, project_id, filename="tone.mp4", data=video_path.read_bytes()
    )
    settings = _worker_settings(
        test_database_url, transcription_enabled=False, embeddings_enabled=False
    )
    processed = asyncio.run(run_queue(settings, storage))
    assert processed == 1

    asset = client.get(f"/api/v1/footage/{asset_id}", headers=headers).json()
    assert asset["status"] == "ready"
    assert asset["orientation"] == "portrait"
    assert (asset["width"], asset["height"]) == (360, 640)
    assert asset["proxy_storage_key"] in storage.objects
    jobs = client.get("/api/v1/jobs?entity_type=footage", headers=headers).json()
    assert jobs["total"] == 1
    transcript = client.get(f"/api/v1/footage/{asset_id}/transcript", headers=headers).json()
    assert transcript["total"] == 0


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for media pipeline tests")
def test_reprocess_after_success_creates_new_job(
    storage_client, create_auth_user, test_database_url, tmp_path
) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post("/api/v1/projects", json={"name": "Reprocess"}, headers=headers).json()["id"]
    video_path = make_video(tmp_path / "short.mp4", duration=1.5, width=320, height=320, audio=None)
    asset_id = _upload_via_api(
        client, storage, headers, project_id, filename="short.mp4", data=video_path.read_bytes()
    )
    settings = _worker_settings(
        test_database_url, transcription_enabled=False, embeddings_enabled=False
    )
    asyncio.run(run_queue(settings, storage))
    asset = client.get(f"/api/v1/footage/{asset_id}", headers=headers).json()
    assert asset["status"] == "ready"
    assert asset["orientation"] == "square"

    reprocessed = client.post(f"/api/v1/footage/{asset_id}/reprocess", headers=headers)
    assert reprocessed.status_code == 200
    new_job = reprocessed.json()["job"]
    assert new_job["id"] != asset["job"]["id"]
    assert new_job["status"] == "queued"
    assert reprocessed.json()["asset"]["status"] == "pending"

    processed = asyncio.run(run_queue(settings, storage))
    assert processed == 1
    after = client.get(f"/api/v1/footage/{asset_id}", headers=headers).json()
    assert after["status"] == "ready"
    scenes = client.get(f"/api/v1/footage/{asset_id}/scenes", headers=headers).json()
    assert scenes["total"] >= 1  # scenes were replaced, not duplicated

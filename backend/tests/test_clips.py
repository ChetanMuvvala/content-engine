from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services import clips as clips_service
from app.services import gemini
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)


def _worker_settings(test_database_url: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": test_database_url,
        "ffmpeg_binary": TEST_FFMPEG,
        "ffprobe_binary": TEST_FFPROBE,
        "job_backoff_seconds": 0.0,
        "worker_poll_interval": 0.05,
        "transcription_enabled": False,
        "embeddings_enabled": False,
        "clip_min_seconds": 3.0,
        "clip_max_seconds": 8.0,
        "max_suggested_clips": 4,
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
    completed = client.post(f"/api/v1/footage/{body['asset']['id']}/complete", headers=headers)
    assert completed.status_code == 200, completed.text
    return body["asset"]["id"]


def _insert_segments(
    database_url: str,
    user_id: object,
    footage_id: str,
    segments: list[tuple[float, float, str]],
    *,
    transcript_text: str | None = None,
) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        for index, (start, end, text) in enumerate(segments):
            conn.execute(
                """
                insert into public.transcript_segments
                  (user_id, footage_id, segment_index, start_seconds, end_seconds, text, words)
                values (%s, %s, %s, %s, %s, %s, '[]'::jsonb)
                """,
                (user_id, footage_id, index, start, end, text),
            )
        if transcript_text is not None:
            conn.execute(
                "update public.footage_assets set transcript_text = %s where id = %s",
                (transcript_text, footage_id),
            )


def test_normalize_suggestions_snaps_and_filters() -> None:
    segments = [
        {"start_seconds": 0.0, "end_seconds": 3.0, "text": "First line."},
        {"start_seconds": 3.0, "end_seconds": 7.0, "text": "Second line."},
        {"start_seconds": 7.0, "end_seconds": 11.0, "text": "Third line."},
        {"start_seconds": 11.0, "end_seconds": 16.0, "text": "Fourth line."},
        {"start_seconds": 16.0, "end_seconds": 22.0, "text": "Fifth line."},
    ]
    candidates = [
        {
            "title": "Good opening moment here",
            "description": "  First   clip  ",
            "content_type": "HOOK",
            "start_seconds": 0.4,
            "end_seconds": 6.6,
            "score": 90,
            "rationale": "Strong start.",
        },
        {
            # Overlaps the first clip and has a lower score, so it is dropped.
            "title": "Overlapping idea",
            "content_type": "story",
            "start_seconds": 2.0,
            "end_seconds": 8.0,
            "score": 0.5,
        },
        {
            # Too long (22 s > 10 s), trims to the best segment end but then overlaps.
            "title": "Too long idea",
            "content_type": "educational",
            "start_seconds": 0.0,
            "end_seconds": 22.0,
            "score": 0.7,
        },
        {
            # Too short after snapping (start and end both land on 16.0).
            "title": "Tiny idea",
            "content_type": "reaction",
            "start_seconds": 16.2,
            "end_seconds": 17.5,
            "score": 0.8,
        },
        {
            "title": "Closing story",
            "content_type": "story",
            "start_seconds": 11.1,
            "end_seconds": 15.8,
            "score": 0.65,
        },
        {
            "title": "Odd advert",
            "content_type": "advert",
            "start_seconds": 7.2,
            "end_seconds": 10.8,
        },
        {"title": "Missing times", "start_seconds": None, "end_seconds": 7.0},
    ]

    result = clips_service.normalize_suggestions(
        candidates, segments, 22.0, min_seconds=4.0, max_seconds=10.0, max_clips=8
    )

    assert [item["title"] for item in result] == [
        "Good opening moment here",
        "Odd advert",
        "Closing story",
    ]
    first, middle, last = result
    assert (first["start_seconds"], first["end_seconds"]) == (0.0, 7.0)
    assert first["content_type"] == "hook"
    assert first["score"] == 0.9
    assert first["description"] == "First clip"
    assert first["transcript_excerpt"] == "First line. Second line."
    assert (middle["start_seconds"], middle["end_seconds"]) == (7.0, 11.0)
    assert middle["content_type"] == "other"
    assert middle["score"] == 0.5
    assert (last["start_seconds"], last["end_seconds"]) == (11.0, 16.0)
    assert last["transcript_excerpt"] == "Fourth line."

    limited = clips_service.normalize_suggestions(
        candidates, segments, 22.0, min_seconds=4.0, max_seconds=10.0, max_clips=1
    )
    assert [item["title"] for item in limited] == ["Good opening moment here"]
    assert clips_service.normalize_suggestions([], segments, 22.0, min_seconds=4, max_seconds=10, max_clips=5) == []


def test_suggest_clips_api_validation(client: TestClient, create_auth_user) -> None:
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Clip validation"}, headers=headers
    ).json()["id"]
    with psycopg.connect(client.app.state.settings.database_url, autocommit=True) as conn:
        footage_id = conn.execute(
            """
            insert into public.footage_assets
              (user_id, project_id, source_type, filename, status, duration_seconds,
               width, height, orientation)
            values (%s, %s, 'upload', 'long.mp4', 'ready', 60.0, 1920, 1080, 'landscape')
            returning id
            """,
            (user_id, project_id),
        ).fetchone()[0]

    missing = client.post(
        "/api/v1/footage/00000000-0000-0000-0000-000000000000/suggest-clips", headers=headers
    )
    assert missing.status_code == 404

    no_transcript = client.post(f"/api/v1/footage/{footage_id}/suggest-clips", headers=headers)
    assert no_transcript.status_code == 409
    assert no_transcript.json()["error"]["code"] == "transcript_not_ready"

    _insert_segments(
        client.app.state.settings.database_url,
        user_id,
        str(footage_id),
        [(0.0, 5.0, "One line.")],
        transcript_text="One line.",
    )
    # The default test app has no Gemini key, so suggestions are unavailable.
    no_ai = client.post(f"/api/v1/footage/{footage_id}/suggest-clips", headers=headers)
    assert no_ai.status_code == 503
    assert no_ai.json()["error"]["code"] == "ai_not_configured"

    listed = client.get(f"/api/v1/suggested-clips?project_id={project_id}", headers=headers)
    assert listed.status_code == 200
    assert listed.json() == {"items": [], "total": 0}

    missing_clip = client.post(
        "/api/v1/suggested-clips/00000000-0000-0000-0000-000000000000/approve",
        headers=headers,
    )
    assert missing_clip.status_code == 404


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for clip extraction tests")
def test_clip_suggestion_and_extraction_flow(
    create_auth_user, test_database_url, tmp_path, monkeypatch
) -> None:
    app = create_app(
        make_settings(
            database_url=test_database_url,
            gemini_api_key="test-gemini-key",
            api_public_url="http://localhost:8000",
            frontend_url="http://localhost:3000",
        )
    )
    storage = InMemoryStorage()
    with TestClient(app) as client:
        app.state.storage = storage
        user_id, token = create_auth_user()
        headers = auth_headers(token)
        project_id = client.post(
            "/api/v1/projects", json={"name": "Long form"}, headers=headers
        ).json()["id"]

        video_path = make_video(
            tmp_path / "long.mp4", duration=12.0, width=640, height=360, audio="speech"
        )
        source_id = _upload_via_api(
            client,
            storage,
            headers,
            project_id,
            filename="long.mp4",
            data=video_path.read_bytes(),
        )
        worker_settings = _worker_settings(test_database_url)
        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 1
        source = client.get(f"/api/v1/footage/{source_id}", headers=headers).json()
        assert source["status"] == "ready"

        _insert_segments(
            test_database_url,
            user_id,
            source_id,
            [(0.0, 4.0, "First sentence."), (4.0, 8.0, "Second sentence."), (8.0, 11.0, "Third sentence.")],
            transcript_text="First sentence. Second sentence. Third sentence.",
        )

        captured: dict[str, object] = {}

        async def fake_suggest(settings, **kwargs):  # type: ignore[no-untyped-def]
            captured.update(kwargs)
            return gemini.ClipSuggestions(
                clips=[
                    gemini.ClipCandidate(
                        title="Opening hook",
                        description="First part.",
                        content_type="hook",
                        start_seconds=0.3,
                        end_seconds=5.2,
                        score=0.9,
                        rationale="Strong opening.",
                    ),
                    gemini.ClipCandidate(
                        title="Closing line",
                        description="",
                        content_type="insight",
                        start_seconds=4.5,
                        end_seconds=10.7,
                        score=0.6,
                        rationale="",
                    ),
                ]
            )

        monkeypatch.setattr(gemini, "suggest_clips", fake_suggest)

        queued = client.post(f"/api/v1/footage/{source_id}/suggest-clips", headers=headers)
        assert queued.status_code == 202, queued.text
        assert queued.json()["job"]["kind"] == "suggest_clips"
        duplicate = client.post(f"/api/v1/footage/{source_id}/suggest-clips", headers=headers)
        assert duplicate.status_code == 202
        assert duplicate.json()["job"]["id"] == queued.json()["job"]["id"]

        processed = asyncio.run(
            run_queue(_worker_settings(test_database_url, gemini_api_key="test-gemini-key"), storage)
        )
        assert processed >= 1
        assert captured["min_seconds"] == 3.0
        assert captured["max_seconds"] == 8.0
        assert captured["max_clips"] == 4

        listed = client.get(f"/api/v1/suggested-clips?project_id={project_id}", headers=headers)
        assert listed.status_code == 200
        payload = listed.json()
        assert payload["total"] == 2
        by_title = {item["title"]: item for item in payload["items"]}
        opening = by_title["Opening hook"]
        closing = by_title["Closing line"]
        assert opening["status"] == "suggested"
        assert opening["content_type"] == "hook"
        assert (opening["start_seconds"], opening["end_seconds"]) == (0.0, 4.0)
        assert opening["transcript_excerpt"] == "First sentence."
        assert opening["score"] == 0.9
        assert opening["job"] is None
        assert (closing["start_seconds"], closing["end_seconds"]) == (4.0, 11.0)
        assert closing["transcript_excerpt"] == "Second sentence. Third sentence."

        # Reject the closing suggestion, then check it stays out of open suggestions.
        rejected = client.post(f"/api/v1/suggested-clips/{closing['id']}/reject", headers=headers)
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "rejected"
        open_only = client.get(
            f"/api/v1/suggested-clips?project_id={project_id}&status=suggested", headers=headers
        ).json()
        assert open_only["total"] == 1

        # Approve the opening suggestion and run extraction plus the follow-up ingest.
        approved = client.post(f"/api/v1/suggested-clips/{opening['id']}/approve", headers=headers)
        assert approved.status_code == 200, approved.text
        approved_body = approved.json()
        assert approved_body["clip"]["status"] == "approved"
        assert approved_body["job"]["kind"] == "extract_clip"
        assert approved_body["job"]["status"] == "queued"

        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 2  # extract_clip + ingest_footage

        after = client.get(f"/api/v1/suggested-clips?project_id={project_id}", headers=headers).json()
        after_by_title = {item["title"]: item for item in after["items"]}
        saved = after_by_title["Opening hook"]
        assert saved["footage_id"] is not None
        assert saved["job"]["kind"] == "extract_clip"
        assert saved["job"]["status"] == "succeeded"

        clip_id = saved["footage_id"]
        clip = client.get(f"/api/v1/footage/{clip_id}", headers=headers).json()
        assert clip["source_type"] == "clip"
        assert clip["parent_footage_id"] == source_id
        assert clip["status"] == "ready", clip.get("processing_error")
        assert clip["title"] == "Opening hook"
        assert 3.5 <= clip["duration_seconds"] <= 4.5
        assert clip["width"] == 640 and clip["height"] == 360
        assert clip["orientation"] == "landscape"
        assert clip["original_storage_key"] in storage.objects
        assert clip["proxy_storage_key"] in storage.objects
        assert clip["thumbnail_storage_key"] in storage.objects
        assert storage.objects[clip["original_storage_key"]][4:8] == b"ftyp"
        assert clip["metadata"]["suggested_clip_id"] == opening["id"]
        assert clip["metadata"]["source_footage_id"] == source_id
        assert clip["metadata"]["source_start_seconds"] == 0.0
        assert clip["metadata"]["source_end_seconds"] == 4.0
        assert clip["metadata"]["content_type"] == "hook"
        assert "clip" in clip["tags"]
        assert clip["transcript_text"] == "First sentence."

        # The saved clip is visible in the project footage list.
        footage = client.get(f"/api/v1/footage?project_id={project_id}", headers=headers).json()
        assert footage["total"] == 2
        assert {item["id"] for item in footage["items"]} == {source_id, clip_id}

        # A saved suggestion cannot be rejected, and approving it again is a no-op.
        reject_saved = client.post(
            f"/api/v1/suggested-clips/{opening['id']}/reject", headers=headers
        )
        assert reject_saved.status_code == 409
        again = client.post(f"/api/v1/suggested-clips/{opening['id']}/approve", headers=headers)
        assert again.status_code == 200
        assert again.json()["clip"]["footage_id"] == clip_id
        assert again.json()["job"]["kind"] == "extract_clip"

        # Deleting the extracted clip keeps the suggestion but clears its footage link.
        deleted = client.delete(f"/api/v1/footage/{clip_id}", headers=headers)
        assert deleted.status_code == 204
        orphan = client.get(f"/api/v1/suggested-clips?project_id={project_id}", headers=headers).json()
        orphan_by_title = {item["title"]: item for item in orphan["items"]}
        assert orphan_by_title["Opening hook"]["footage_id"] is None

        client.delete(f"/api/v1/projects/{project_id}", headers=headers)

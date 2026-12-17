from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from app.core.config import Settings
from app.services import cleanup as cleanup_service
from app.services import media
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
    }
    values.update(overrides)
    return make_settings(**values)


def _upload_via_api(
    client,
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


def test_cleanup_plan_detects_pauses_fillers_and_retakes() -> None:
    words = [
        {"word": "I", "start": 0.30, "end": 0.40},
        {"word": "want", "start": 0.42, "end": 0.60},
        {"word": "to", "start": 0.61, "end": 0.70},
        {"word": "say", "start": 0.71, "end": 0.95},
        {"word": "I", "start": 1.20, "end": 1.30},
        {"word": "want", "start": 1.31, "end": 1.45},
        {"word": "to", "start": 1.46, "end": 1.55},
        {"word": "say", "start": 1.56, "end": 1.80},
        {"word": "um", "start": 1.85, "end": 2.05},
        {"word": "hello", "start": 3.20, "end": 3.60},
    ]
    footage_id = uuid4()
    plan = cleanup_service.build_cleanup_plan(footage_id, 4.2, words)

    assert plan.footage_id == footage_id
    assert plan.has_word_timestamps is True
    assert [cut.label for cut in plan.cuts] == [
        "Repeated start",
        "Filler word",
        "Pause",
        "Silence",
    ]
    repeated = plan.cuts[0]
    assert repeated.text == "I want to say"
    assert 0.2 <= repeated.start_seconds <= 0.3
    assert 1.1 <= repeated.end_seconds <= 1.25

    filler = plan.cuts[1]
    assert filler.text == "um"
    assert 1.8 <= filler.start_seconds <= 1.85
    assert 2.05 <= filler.end_seconds <= 2.1

    pause = plan.cuts[2]
    assert "Pause" in pause.detail
    assert 2.1 <= pause.start_seconds <= 2.2
    assert 3.05 <= pause.end_seconds <= 3.15

    silence = plan.cuts[3]
    assert silence.start_seconds > 3.6
    assert silence.end_seconds == 4.2

    # Cuts never overlap and total kept time matches the plan.
    for first, second in zip(plan.cuts, plan.cuts[1:]):
        assert first.end_seconds <= second.start_seconds
    removed = sum(cut.end_seconds - cut.start_seconds for cut in plan.cuts)
    assert abs(plan.removed_seconds - removed) < 0.01
    assert abs(plan.keep_seconds - (4.2 - plan.removed_seconds)) < 0.01
    assert plan.audio.denoise is True
    assert plan.audio.normalize is True
    assert plan.audio.target_lufs == -14.0
    assert plan.notes == []
    assert cleanup_service.build_cleanup_plan(footage_id, 4.2, words) == plan


def test_cleanup_plan_without_words_keeps_audio_fix_available() -> None:
    footage_id = uuid4()
    plan = cleanup_service.build_cleanup_plan(footage_id, 3.0, [])
    assert plan.cuts == []
    assert plan.has_word_timestamps is False
    assert plan.keep_seconds == 3.0
    assert any("No word timestamps" in note for note in plan.notes)
    assert plan.audio.has_action() is True
    with pytest.raises(ValueError):
        cleanup_service.normalize_cut_ranges([], 0.0)


def test_normalize_cut_ranges_validates_and_merges() -> None:
    normalized = cleanup_service.normalize_cut_ranges(
        [
            {"start_seconds": 1.0, "end_seconds": 1.6},
            {"start_seconds": 1.5, "end_seconds": 2.0},
            {"start_seconds": 0.2, "end_seconds": 0.4},
        ],
        5.0,
    )
    assert [(cut.start_seconds, cut.end_seconds) for cut in normalized] == [
        (0.2, 0.4),
        (1.0, 2.0),
    ]

    with pytest.raises(ValueError):
        cleanup_service.normalize_cut_ranges(
            [{"start_seconds": 2.0, "end_seconds": 1.9}], 5.0
        )
    with pytest.raises(ValueError):
        cleanup_service.normalize_cut_ranges(
            [{"start_seconds": 0.0, "end_seconds": 4.8}], 5.0
        )
    with pytest.raises(ValueError):
        cleanup_service.normalize_cut_ranges(
            [{"start_seconds": 0.0, "end_seconds": 6.0}], 5.0
        )


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is not available")
def test_cleanup_api_and_worker_flow(
    tmp_path: Path, storage_client, test_database_url: str, create_auth_user
) -> None:
    client, storage = storage_client
    assert isinstance(storage, InMemoryStorage)
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Talking head"}, headers=headers
    ).json()["id"]

    video_path = make_video(
        tmp_path / "talking.mp4", duration=4.0, width=640, height=360, audio="speech"
    )
    source_id = _upload_via_api(
        client,
        storage,
        headers,
        project_id,
        filename="talking.mp4",
        data=video_path.read_bytes(),
    )
    worker_settings = _worker_settings(test_database_url)
    processed = asyncio.run(run_queue(worker_settings, storage))
    assert processed >= 1
    source = client.get(f"/api/v1/footage/{source_id}", headers=headers).json()
    assert source["status"] == "ready", source.get("processing_error")

    words = [
        {"word": "Hello", "start": 0.3, "end": 0.7},
        {"word": "um", "start": 0.8, "end": 1.0},
        {"word": "this", "start": 2.0, "end": 2.3},
        {"word": "works", "start": 2.4, "end": 2.9},
    ]
    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute(
            """
            insert into public.transcript_segments
              (user_id, footage_id, segment_index, start_seconds, end_seconds, text, words)
            values (%s, %s, 0, 0.3, 2.9, %s, %s::jsonb)
            """,
            (
                user_id,
                source_id,
                "Hello um this works",
                json.dumps(words),
            ),
        )

    plan_response = client.post(
        f"/api/v1/footage/{source_id}/cleanup/plan", headers=headers
    )
    assert plan_response.status_code == 200, plan_response.text
    plan = plan_response.json()
    kinds = [cut["kind"] for cut in plan["cuts"]]
    assert "filler" in kinds
    assert "pause" in kinds
    assert plan["has_word_timestamps"] is True

    # Validation failures do not create jobs or child assets.
    no_op = client.post(
        f"/api/v1/footage/{source_id}/cleanup",
        headers=headers,
        json={
            "cuts": [],
            "audio": {
                "denoise": False,
                "high_pass": False,
                "normalize": False,
                "noise_reduction_db": 12,
                "high_pass_hz": 80,
                "target_lufs": -14.0,
                "true_peak_db": -1.5,
            },
        },
    )
    assert no_op.status_code == 422
    bad_cut = client.post(
        f"/api/v1/footage/{source_id}/cleanup",
        headers=headers,
        json={"cuts": [{"start_seconds": 0.0, "end_seconds": 10.0}]},
    )
    assert bad_cut.status_code == 422
    overlap = client.post(
        f"/api/v1/footage/{source_id}/cleanup",
        headers=headers,
        json={"cuts": [{"start_seconds": 1.0, "end_seconds": 0.5}]},
    )
    assert overlap.status_code == 422

    # Approve only the filler and pause cuts. The trailing silence stays.
    approved = [
        {"start_seconds": cut["start_seconds"], "end_seconds": cut["end_seconds"]}
        for cut in plan["cuts"]
        if cut["kind"] in ("filler", "pause")
    ]
    assert len(approved) == 2
    applied_response = client.post(
        f"/api/v1/footage/{source_id}/cleanup",
        headers=headers,
        json={"cuts": approved, "audio": plan["audio"]},
    )
    assert applied_response.status_code == 201, applied_response.text
    applied = applied_response.json()
    assert applied["cuts_applied"] == 2
    assert applied["job"]["kind"] == "cleanup_footage"
    assert applied["job"]["status"] == "queued"
    assert applied["asset"]["status"] == "processing"
    assert applied["asset"]["parent_footage_id"] == source_id
    assert applied["asset"]["tags"] == ["cleaned"]
    assert applied["asset"]["metadata"]["cleanup_source_footage_id"] == source_id
    assert len(applied["asset"]["metadata"]["cleanup_cuts"]) == 2
    assert applied["asset"]["metadata"]["cleanup_audio"]["normalize"] is True
    output_id = applied["asset"]["id"]

    processed = asyncio.run(run_queue(worker_settings, storage))
    assert processed >= 2  # cleanup_footage + ingest_footage
    cleaned = client.get(f"/api/v1/footage/{output_id}", headers=headers).json()
    assert cleaned["status"] == "ready", cleaned.get("processing_error")
    assert cleaned["source_type"] == "clip"
    assert cleaned["parent_footage_id"] == source_id
    assert cleaned["title"].endswith("(clean)")
    assert cleaned["filename"] == "talking-clean.mp4"
    assert "cleaned" in cleaned["tags"]
    assert cleaned["original_storage_key"] in storage.objects
    assert cleaned["proxy_storage_key"] in storage.objects
    assert cleaned["thumbnail_storage_key"] in storage.objects

    expected_duration = source["duration_seconds"] - sum(
        cut["end_seconds"] - cut["start_seconds"] for cut in approved
    )
    assert abs(cleaned["duration_seconds"] - expected_duration) < 0.45
    cleaned_file = tmp_path / "cleaned.mp4"
    cleaned_file.write_bytes(storage.objects[cleaned["original_storage_key"]])
    probe = media.probe_video(cleaned_file, ffprobe_binary=TEST_FFPROBE)
    assert probe["has_audio"] is True
    assert probe["width"] == 640 and probe["height"] == 360
    assert abs(probe["duration_seconds"] - expected_duration) < 0.45

    # Original footage is unchanged.
    original_after = client.get(f"/api/v1/footage/{source_id}", headers=headers).json()
    assert original_after["status"] == "ready"
    assert original_after["duration_seconds"] == source["duration_seconds"]
    assert original_after["parent_footage_id"] is None

    # Audio-only cleanup is allowed when no cuts are approved.
    audio_only = client.post(
        f"/api/v1/footage/{source_id}/cleanup",
        headers=headers,
        json={"cuts": [], "audio": plan["audio"]},
    )
    assert audio_only.status_code == 201, audio_only.text
    assert audio_only.json()["cuts_applied"] == 0
    audio_output_id = audio_only.json()["asset"]["id"]
    processed = asyncio.run(run_queue(worker_settings, storage))
    assert processed >= 2
    audio_cleaned = client.get(
        f"/api/v1/footage/{audio_output_id}", headers=headers
    ).json()
    assert audio_cleaned["status"] == "ready", audio_cleaned.get("processing_error")
    assert abs(audio_cleaned["duration_seconds"] - source["duration_seconds"]) < 0.45

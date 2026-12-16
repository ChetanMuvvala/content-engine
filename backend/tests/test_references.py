from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.services import audio_analysis, gemini
from app.services import references as references_service
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    SPEECH_FIXTURE,
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    run_queue,
)


def _worker_settings(test_database_url: str, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": test_database_url,
        "ffmpeg_binary": TEST_FFMPEG,
        "ffprobe_binary": TEST_FFPROBE,
        "job_backoff_seconds": 0.0,
        "worker_poll_interval": 0.05,
        "transcription_enabled": True,
        "embeddings_enabled": False,
        "gemini_api_key": "test-gemini-key",
        "reference_max_ai_frames": 1,
        "reference_max_segments": 10,
    }
    values.update(overrides)
    return make_settings(**values)


def _make_cut_video(path: Path) -> Path:
    """Two 4 s solid-color shots with speech audio, so a hard cut at ~4 s is real."""
    command = [
        TEST_FFMPEG,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=0xB00020:size=540x960:rate=24:duration=4",
        "-f",
        "lavfi",
        "-i",
        "color=c=0x1030C0:size=540x960:rate=24:duration=4",
        "-i",
        str(SPEECH_FIXTURE),
        "-filter_complex",
        "[0:v][1:v]concat=n=2:v=1:a=0[v]",
        "-map",
        "[v]",
        "-map",
        "2:a:0",
        "-t",
        "8",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed building cut video: {result.stderr[-400:]}")
    return path


def _upload_reference(
    client: TestClient,
    storage: InMemoryStorage,
    headers: dict[str, str],
    project_id: str,
    *,
    filename: str,
    data: bytes,
    title: str | None = None,
) -> str:
    created = client.post(
        "/api/v1/references/uploads",
        json={
            "project_id": project_id,
            "filename": filename,
            "size_bytes": len(data),
            "mime_type": "video/mp4",
            "title": title,
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    storage.objects[body["upload"]["storage_key"]] = data
    completed = client.post(
        f"/api/v1/references/{body['reference']['id']}/complete", headers=headers
    )
    assert completed.status_code == 200, completed.text
    return body["reference"]["id"]


def test_aspect_ratio_pacing_and_blueprint_merge() -> None:
    assert references_service.aspect_ratio(1080, 1920) == "9:16"
    assert references_service.aspect_ratio(1920, 1080) == "16:9"
    assert references_service.aspect_ratio(1000, 1000) == "1:1"

    measured = [
        {
            "index": 0,
            "start_seconds": 0.0,
            "end_seconds": 2.0,
            "frame_path": None,
            "palette": ["#B00020", "#FFFFFF"],
            "brightness": 0.41,
            "face_count": 1,
            "subject": "person",
            "screen_position": "center",
            "headroom": 0.1,
            "face_coverage": 0.22,
            "shot_scale": "close_up",
            "camera_motion": {"type": "push_in", "intensity": 0.4},
            "zoom": {"start_scale": 1.0, "end_scale": 1.08},
            "zoom_delta": 0.08,
            "motion_energy": 0.2,
        },
        {
            "index": 1,
            "start_seconds": 2.0,
            "end_seconds": 2.6,
            "frame_path": None,
            "palette": ["#FFFFFF"],
            "brightness": 0.9,
            "face_count": 1,
            "subject": "person",
            "screen_position": "left",
            "headroom": 0.2,
            "face_coverage": 0.08,
            "shot_scale": "medium",
            "camera_motion": {"type": "static", "intensity": 0.0},
            "zoom": {"start_scale": 1.0, "end_scale": 1.0},
            "zoom_delta": 0.0,
            "motion_energy": 0.0,
        },
        {
            "index": 2,
            "start_seconds": 2.6,
            "end_seconds": 6.0,
            "frame_path": None,
            "palette": ["#1030C0"],
            "brightness": 0.3,
            "face_count": 0,
            "subject": "unknown",
            "screen_position": "unknown",
            "headroom": None,
            "face_coverage": None,
            "shot_scale": None,
            "camera_motion": {"type": "pan_right", "intensity": 0.3},
            "zoom": {"start_scale": 1.0, "end_scale": 1.0},
            "zoom_delta": 0.0,
            "motion_energy": 0.1,
        },
    ]
    gemini_payload = {
        "summary": {
            "topic": "Money habits",
            "hook": "Stop wasting money.",
            "conclusion": "Save first.",
            "structure": ["hook", "problem", "proof", "cta"],
        },
        "segments": [
            {
                "index": 0,
                "shot_type": "talking_head_closeup",
                "role": "hook",
                "energy": "high",
                "visual_query": "close up face talking to camera",
                "semantic_query": "person warns about a money mistake",
                "must_include": ["person"],
                "avoid": ["text overlay in source"],
                "captions_visible": True,
                "on_screen_text": [
                    {
                        "text": "STOP DOING THIS",
                        "role": "hook",
                        "visible_from_fraction": 0.1,
                        "visible_to_fraction": 0.5,
                        "position_x": 0.5,
                        "position_y": 0.72,
                        "family_class": "bold_sans",
                        "uppercase": True,
                        "size_ratio": 0.07,
                        "animation": "pop",
                        "color": "#ffd400",
                        "highlight_color": "#FFD400",
                    },
                    {
                        "text": "Late caption",
                        "role": "caption",
                        "visible_from_fraction": 0.9,
                        "visible_to_fraction": 0.2,
                        "position_x": 2.0,
                        "position_y": -0.2,
                        "family_class": "bold_sans",
                        "uppercase": False,
                        "size_ratio": 2.0,
                        "animation": "fade",
                        "color": "white",
                        "highlight_color": "",
                    },
                    {
                        "text": "   ",
                        "role": "caption",
                        "visible_from_fraction": 0.0,
                        "visible_to_fraction": 1.0,
                    },
                ],
            },
            {
                "index": 2,
                "shot_type": "b_roll",
                "role": "cta",
                "energy": "medium",
                "visual_query": "hands saving coins",
                "semantic_query": "coins dropped into a jar",
                "must_include": [],
                "avoid": [],
                "captions_visible": False,
                "on_screen_text": [],
            },
        ],
        "captions": {
            "present": True,
            "preset": "word_highlight",
            "uppercase": True,
            "summary": "Bold uppercase captions at the bottom.",
        },
        "audio_summary": {"music_style": "upbeat lofi"},
    }
    transcript = [
        {"start_seconds": 0.0, "end_seconds": 1.0, "text": "Stop wasting money."},
        {"start_seconds": 1.0, "end_seconds": 2.3, "text": "Here is why."},
        {"start_seconds": 2.7, "end_seconds": 5.5, "text": "Save first."},
    ]
    audio = {
        "has_audio": True,
        "music_bpm": 120.0,
        "beat_markers": [0.5, 2.2, 3.0, 9.0],
        "background_audio_present": True,
        "background_db": -20.0,
        "sfx_count": 0,
    }
    blueprint = references_service.build_blueprint(
        duration_seconds=6.0,
        width=1920,
        height=1080,
        fps=30.0,
        orientation="landscape",
        title="Money reference",
        measured_segments=measured,
        gemini_result=gemini_payload,
        transcript=transcript,
        audio=audio,
        model="test-model",
        generated_at="2026-12-16T00:00:00+00:00",
        transcript_language="en",
        notes=["note one"],
    )

    assert blueprint["schema_version"] == "1.0"
    assert blueprint["duration_seconds"] == 6.0
    assert blueprint["canvas"] == {
        "width": 1920,
        "height": 1080,
        "fps": 30.0,
        "aspect_ratio": "16:9",
    }
    assert blueprint["summary"]["topic"] == "Money habits"
    assert blueprint["summary"]["structure"] == ["hook", "problem", "proof", "cta"]
    assert blueprint["pacing"] == {
        "cuts_per_minute": 20.0,
        "median_cut_seconds": 2.0,
        "opening_cut_seconds": 2.0,
    }
    segments = blueprint["segments"]
    assert [seg["index"] for seg in segments] == [0, 1, 2]
    assert [(seg["start_seconds"], seg["end_seconds"]) for seg in segments] == [
        (0.0, 2.0),
        (2.0, 2.6),
        (2.6, 6.0),
    ]

    first = segments[0]
    assert first["shot_type"] == "talking_head_closeup"
    assert first["content"] == {"transcript": "Stop wasting money. Here is why.", "role": "hook"}
    assert first["audio"]["speech"] is True
    assert first["audio"]["music"] is True
    assert first["audio"]["beat_markers"] == [0.5]
    assert first["framing"] == {
        "subject": "person",
        "screen_position": "center",
        "headroom": 0.1,
        "face_coverage": 0.22,
    }
    assert first["camera_motion"] == {"type": "push_in", "intensity": 0.4}
    assert first["zoom"] == {"start_scale": 1.0, "end_scale": 1.08}
    assert first["replacement_requirement"]["semantic_query"] == (
        "person warns about a money mistake"
    )
    assert first["replacement_requirement"]["orientation"] == "landscape"
    assert first["replacement_requirement"]["min_source_seconds"] == 2.0
    assert first["replacement_requirement"]["energy"] == "high"
    texts = first["on_screen_text"]
    assert len(texts) == 2
    assert texts[0]["text"] == "STOP DOING THIS"
    assert (texts[0]["start_seconds"], texts[0]["end_seconds"]) == (0.2, 1.0)
    assert texts[0]["color"] == "#FFD400"
    assert texts[0]["highlight_color"] == "#FFD400"
    assert texts[0]["position"] == {"x": 0.5, "y": 0.72}
    assert texts[1]["text"] == "Late caption"
    # End fraction before start fraction is pulled back inside the segment.
    assert (texts[1]["start_seconds"], texts[1]["end_seconds"]) == (1.8, 1.9)
    assert texts[1]["position"] == {"x": 1.0, "y": 0.0}
    assert texts[1]["font"]["size_ratio"] == 0.3
    assert texts[1]["color"] == "#FFFFFF"
    assert texts[1]["highlight_color"] is None

    second = segments[1]
    # Gemini skipped this index: fall back to measured shot scale and safe defaults.
    assert second["shot_type"] == "talking_head_medium"
    assert second["content"] == {"transcript": "Here is why.", "role": "other"}
    assert second["replacement_requirement"]["semantic_query"]
    assert second["replacement_requirement"]["visual_query"]
    assert second["replacement_requirement"]["must_include"] == ["person"]
    assert second["replacement_requirement"]["energy"] == "medium"
    assert second["on_screen_text"] == []

    third = segments[2]
    assert third["shot_type"] == "b_roll"
    assert third["content"]["role"] == "cta"
    assert third["content"]["transcript"] == "Save first."
    assert third["audio"]["speech"] is True
    assert third["audio"]["beat_markers"] == [3.0]
    assert third["replacement_requirement"]["energy"] == "medium"
    assert third["framing"]["subject"] == "unknown"
    assert third["framing"]["screen_position"] == "unknown"
    assert third["measured"]["palette"] == ["#1030C0"]
    assert third["measured"]["face_count"] == 0

    assert blueprint["captions"] == {
        "present": True,
        "style": {"preset": "word_highlight", "uppercase": True},
        "summary": "Bold uppercase captions at the bottom.",
    }
    assert blueprint["audio_summary"] == {
        "has_voiceover": True,
        "music_bpm": 120.0,
        "music_style": "upbeat lofi",
        "sfx_count": 0,
        "background_audio_present": True,
        "background_db": -20.0,
    }
    assert blueprint["metadata"]["model"] == "test-model"
    assert blueprint["metadata"]["transcript_language"] == "en"
    assert blueprint["metadata"]["notes"] == ["note one"]

    with pytest.raises(references_service.BlueprintError):
        references_service.build_blueprint(
            duration_seconds=6.0,
            width=1920,
            height=1080,
            fps=30.0,
            orientation="landscape",
            title=None,
            measured_segments=[{**measured[0], "index": 0, "end_seconds": 0.0}],
            gemini_result={},
            transcript=[],
            audio=audio,
            model="test-model",
            generated_at="2026-12-16T00:00:00+00:00",
        )
    with pytest.raises(references_service.BlueprintError):
        references_service.build_blueprint(
            duration_seconds=6.0,
            width=1920,
            height=1080,
            fps=30.0,
            orientation="landscape",
            title=None,
            measured_segments=[],
            gemini_result={},
            transcript=[],
            audio=audio,
            model="test-model",
            generated_at="2026-12-16T00:00:00+00:00",
        )


def test_analyze_audio_measures_onsets_and_tempo() -> None:
    import numpy as np

    sample_rate = 16000
    duration = 4.0
    samples = np.zeros(int(sample_rate * duration), dtype="float32")
    burst = int(0.03 * sample_rate)
    burst_t = np.arange(burst) / float(sample_rate)
    click = (
        0.8 * np.exp(-burst_t / 0.008) * np.sin(2 * np.pi * 1000 * burst_t)
    ).astype("float32")
    for k in range(8):
        start = int(k * 0.5 * sample_rate)
        samples[start : start + burst] += click

    result = audio_analysis.analyze_audio(
        samples, duration_seconds=duration, speech_spans=[(0.0, 2.0)]
    )
    assert result["has_audio"] is True
    assert result["onset_count"] >= 6
    # A click that starts exactly at sample 0 has no rising edge; the first detected
    # onset is the second click at 0.5 s.
    assert 0.4 <= result["beat_markers"][0] <= 0.6
    assert result["beat_markers"][-1] >= 3.4
    assert result["music_bpm"] is not None
    assert 110.0 <= result["music_bpm"] <= 126.0
    assert result["speech_coverage"] == 0.5
    assert result["sfx_count"] == 0
    assert result["loudness_db"] is not None and result["background_db"] is not None

    silent = audio_analysis.analyze_audio(
        np.zeros(sample_rate * 2, dtype="float32"), duration_seconds=2.0
    )
    assert silent["has_audio"] is True
    assert silent["onset_count"] == 0
    assert silent["beat_markers"] == []
    assert silent["music_bpm"] is None
    assert silent["background_audio_present"] is False

    none = audio_analysis.analyze_audio(None, duration_seconds=2.0)
    assert none["has_audio"] is False
    assert none["beat_markers"] == []
    assert none["music_bpm"] is None


def test_reference_api_validation(storage_client, create_auth_user) -> None:
    client, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Reference validation"}, headers=headers
    ).json()["id"]

    missing_project = client.post(
        "/api/v1/references/uploads",
        json={
            "project_id": "00000000-0000-0000-0000-000000000000",
            "filename": "ref.mp4",
            "size_bytes": 100,
        },
        headers=headers,
    )
    assert missing_project.status_code == 404

    bad_ext = client.post(
        "/api/v1/references/uploads",
        json={"project_id": project_id, "filename": "notes.txt", "size_bytes": 100},
        headers=headers,
    )
    assert bad_ext.status_code == 422
    empty = client.post(
        "/api/v1/references/uploads",
        json={"project_id": project_id, "filename": "ref.mp4", "size_bytes": 0},
        headers=headers,
    )
    assert empty.status_code == 422

    created = client.post(
        "/api/v1/references/uploads",
        json={
            "project_id": project_id,
            "filename": "my ref.mp4",
            "size_bytes": 12,
            "mime_type": "video/mp4",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    reference = body["reference"]
    reference_id = reference["id"]
    storage_key = body["upload"]["storage_key"]
    assert storage_key == (
        f"projects/{project_id}/references/{reference_id}/original/my_ref.mp4"
    )
    assert reference["title"] == "my ref"
    assert reference["platform"] == "upload"
    assert reference["storage_location"] == "supabase"
    assert reference["original_storage_key"] == storage_key
    assert reference["analysis_status"] == "pending"
    assert reference["orientation"] == "unknown"
    assert reference["metadata"]["filename"] == "my ref.mp4"
    assert body["upload"]["url"].startswith("https://storage.test/upload/")

    # Complete before the browser upload lands in storage.
    missing_upload = client.post(f"/api/v1/references/{reference_id}/complete", headers=headers)
    assert missing_upload.status_code == 409
    assert missing_upload.json()["error"]["code"] == "upload_missing"

    storage.objects[storage_key] = b"0123456789"
    completed = client.post(f"/api/v1/references/{reference_id}/complete", headers=headers)
    assert completed.status_code == 200, completed.text
    completed_ref = completed.json()["reference"]
    assert completed_ref["size_bytes"] == 10
    assert completed_ref["analysis_status"] == "pending"
    assert completed_ref["job"] is None
    assert completed_ref["latest_blueprint"] is None
    # Completing again is a safe no-op.
    again = client.post(f"/api/v1/references/{reference_id}/complete", headers=headers)
    assert again.status_code == 200

    # The default test app has no Gemini key, so analysis is unavailable.
    no_ai = client.post(f"/api/v1/references/{reference_id}/analyze", headers=headers)
    assert no_ai.status_code == 503
    assert no_ai.json()["error"]["code"] == "ai_not_configured"
    missing_ref = client.post(
        "/api/v1/references/00000000-0000-0000-0000-000000000000/analyze",
        headers=headers,
    )
    assert missing_ref.status_code == 404

    listed = client.get(f"/api/v1/references?project_id={project_id}", headers=headers)
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == reference_id
    assert payload["items"][0]["latest_blueprint"] is None

    one = client.get(f"/api/v1/references/{reference_id}", headers=headers)
    assert one.status_code == 200
    assert one.json()["id"] == reference_id
    assert client.get(
        "/api/v1/references/00000000-0000-0000-0000-000000000000", headers=headers
    ).status_code == 404

    no_blueprint = client.get(f"/api/v1/references/{reference_id}/blueprint", headers=headers)
    assert no_blueprint.status_code == 404
    assert no_blueprint.json()["error"]["code"] == "blueprint_not_ready"
    no_thumbnail = client.get(
        f"/api/v1/references/{reference_id}/thumbnail", headers=headers
    )
    assert no_thumbnail.status_code == 404

    missing_patch = client.patch(
        "/api/v1/blueprints/00000000-0000-0000-0000-000000000000",
        json={"name": "New name"},
        headers=headers,
    )
    assert missing_patch.status_code == 404

    deleted = client.delete(f"/api/v1/references/{reference_id}", headers=headers)
    assert deleted.status_code == 204
    assert storage_key in storage.deleted
    assert client.get(f"/api/v1/references/{reference_id}", headers=headers).status_code == 404
    after = client.get(f"/api/v1/references?project_id={project_id}", headers=headers).json()
    assert after == {"items": [], "total": 0}

    client.delete(f"/api/v1/projects/{project_id}", headers=headers)


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for reference analysis tests")
def test_reference_analysis_flow(create_auth_user, test_database_url, tmp_path, monkeypatch) -> None:
    from app.services import transcription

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
            "/api/v1/projects", json={"name": "References"}, headers=headers
        ).json()["id"]

        video_path = _make_cut_video(tmp_path / "reference.mp4")
        reference_id = _upload_reference(
            client,
            storage,
            headers,
            project_id,
            filename="reference.mp4",
            data=video_path.read_bytes(),
            title="Money reference",
        )

        def fake_transcribe(wav_path, settings):  # type: ignore[no-untyped-def]
            assert Path(wav_path).exists()
            return {
                "language": "en",
                "text": "First line. Second line. Third line.",
                "segments": [
                    {
                        "segment_index": 0,
                        "start_seconds": 0.0,
                        "end_seconds": 2.0,
                        "text": "First line.",
                        "words": [],
                    },
                    {
                        "segment_index": 1,
                        "start_seconds": 2.0,
                        "end_seconds": 3.5,
                        "text": "Second line.",
                        "words": [],
                    },
                    {
                        "segment_index": 2,
                        "start_seconds": 4.2,
                        "end_seconds": 7.5,
                        "text": "Third line.",
                        "words": [],
                    },
                ],
            }

        monkeypatch.setattr(transcription, "transcribe_wav", fake_transcribe)

        captured: dict[str, object] = {}

        async def fake_analyze_reference(settings, **kwargs):  # type: ignore[no-untyped-def]
            captured.update(kwargs)
            measured = kwargs["segments"]
            out = []
            for position, item in enumerate(measured):
                index = int(item["index"])
                role = "hook" if index == 0 else ("cta" if index == len(measured) - 1 else "context")
                texts = []
                if index == 0:
                    texts.append(
                        gemini.ReferenceTextOut(
                            text="STOP DOING THIS",
                            role="hook",
                            visible_from_fraction=0.1,
                            visible_to_fraction=0.6,
                            position_x=0.5,
                            position_y=0.7,
                            family_class="bold_sans",
                            uppercase=True,
                            size_ratio=0.07,
                            animation="pop",
                            color="#ffd400",
                            highlight_color="",
                        )
                    )
                out.append(
                    gemini.ReferenceSegmentOut(
                        index=index,
                        shot_type="talking_head_closeup" if position == 0 else "b_roll",
                        role=role,
                        energy="high",
                        visual_query=f"visual query {index}",
                        semantic_query=f"semantic query {index}",
                        must_include=["person"] if position == 0 else [],
                        avoid=["text overlay in source"],
                        captions_visible=index == 0,
                        on_screen_text=texts,
                    )
                )
            assert len(kwargs["frames"]) >= 1
            return gemini.ReferenceAnalysis(
                summary=gemini.ReferenceSummaryOut(
                    topic="Reference topic",
                    hook="A strong opening.",
                    conclusion="A clear ending.",
                    structure=["hook", "context", "cta"],
                ),
                segments=out,
                captions=gemini.ReferenceCaptionsOut(
                    present=True,
                    preset="word_highlight",
                    uppercase=True,
                    summary="Bold uppercase captions.",
                ),
                audio_summary=gemini.ReferenceAudioOut(music_style="upbeat"),
            )

        monkeypatch.setattr(gemini, "analyze_reference", fake_analyze_reference)

        queued = client.post(f"/api/v1/references/{reference_id}/analyze", headers=headers)
        assert queued.status_code == 202, queued.text
        assert queued.json()["job"]["kind"] == "analyze_reference"
        assert queued.json()["job"]["status"] == "queued"
        duplicate = client.post(f"/api/v1/references/{reference_id}/analyze", headers=headers)
        assert duplicate.status_code == 202
        assert duplicate.json()["job"]["id"] == queued.json()["job"]["id"]

        processed = asyncio.run(run_queue(_worker_settings(test_database_url), storage))
        assert processed >= 1

        reference = client.get(f"/api/v1/references/{reference_id}", headers=headers).json()
        assert reference["analysis_status"] == "ready", reference.get("analysis_error")
        assert reference["analysis_error"] is None
        assert reference["job"]["kind"] == "analyze_reference"
        assert reference["job"]["status"] == "succeeded"
        assert 7.5 <= reference["duration_seconds"] <= 8.2
        assert reference["width"] == 540 and reference["height"] == 960
        assert reference["orientation"] == "portrait"
        assert abs(reference["fps"] - 24.0) < 0.5
        assert reference["proxy_storage_key"] in storage.objects
        assert reference["thumbnail_storage_key"] in storage.objects
        assert reference["metadata"]["has_audio"] is True
        assert reference["metadata"]["cuts"] >= 1
        assert reference["metadata"]["transcript_language"] == "en"
        assert reference["latest_blueprint"]["version"] == 1
        assert reference["latest_blueprint"]["status"] == "ready"
        assert reference["latest_blueprint"]["name"] == "Reference topic"

        # Worker received measured facts, the fake transcript and one still frame.
        assert len(captured["frames"]) == 1
        assert captured["frames"][0]["data"][:3] == b"\xff\xd8\xff"
        assert len(captured["transcript"]) == 3
        assert captured["segments"][0]["palette"]
        assert captured["segments"][0]["index"] == 0
        assert captured["orientation"] == "portrait"

        job = client.get(
            f"/api/v1/jobs/{queued.json()['job']['id']}", headers=headers
        ).json()
        assert job["status"] == "succeeded"
        assert job["progress"] == 100
        assert job["result"]["frames_sent"] == 1
        assert job["result"]["segments"] >= 1
        assert job["result"]["transcript_segments"] == 3

        blueprint_resp = client.get(
            f"/api/v1/references/{reference_id}/blueprint", headers=headers
        )
        assert blueprint_resp.status_code == 200, blueprint_resp.text
        blueprint_doc = blueprint_resp.json()
        blueprint = blueprint_doc["blueprint"]
        assert blueprint_doc["schema_version"] == "1.0"
        assert blueprint_doc["version"] == 1
        assert blueprint_doc["is_template"] is False
        assert blueprint["schema_version"] == "1.0"
        assert blueprint["canvas"]["width"] == 540
        assert blueprint["canvas"]["height"] == 960
        assert blueprint["canvas"]["aspect_ratio"] == "9:16"
        assert abs(blueprint["canvas"]["fps"] - 24.0) < 0.5
        assert blueprint["summary"] == {
            "topic": "Reference topic",
            "hook": "A strong opening.",
            "conclusion": "A clear ending.",
            "structure": ["hook", "context", "cta"],
        }
        segments = blueprint["segments"]
        assert len(segments) == job["result"]["segments"]
        assert [seg["index"] for seg in segments] == list(range(len(segments)))
        assert segments[0]["start_seconds"] == 0.0
        assert abs(segments[-1]["end_seconds"] - blueprint["duration_seconds"]) < 0.1
        for previous, current in zip(segments, segments[1:]):
            assert abs(previous["end_seconds"] - current["start_seconds"]) < 0.01
        assert segments[0]["content"]["role"] == "hook"
        assert segments[-1]["content"]["role"] == "cta"
        assert segments[0]["shot_type"] == "talking_head_closeup"
        assert segments[0]["replacement_requirement"]["semantic_query"] == "semantic query 0"
        assert segments[0]["replacement_requirement"]["orientation"] == "portrait"
        assert segments[0]["measured"]["palette"]
        assert segments[0]["camera_motion"]["type"] in (
            "static",
            "handheld",
            "push_in",
            "pull_out",
            "pan_left",
            "pan_right",
            "tilt_up",
            "tilt_down",
        )
        assert segments[0]["zoom"]["start_scale"] == 1.0
        assert segments[0]["framing"]["subject"] in ("person", "unknown")
        texts = segments[0]["on_screen_text"]
        assert len(texts) == 1
        assert texts[0]["text"] == "STOP DOING THIS"
        assert texts[0]["color"] == "#FFD400"
        assert texts[0]["highlight_color"] is None
        assert 0.0 <= texts[0]["start_seconds"] < texts[0]["end_seconds"]
        assert texts[0]["end_seconds"] <= segments[0]["end_seconds"]
        all_transcript = " ".join(seg["content"]["transcript"] for seg in segments)
        assert "First line." in all_transcript
        assert "Third line." in all_transcript
        assert blueprint["captions"] == {
            "present": True,
            "style": {"preset": "word_highlight", "uppercase": True},
            "summary": "Bold uppercase captions.",
        }
        assert blueprint["audio_summary"]["has_voiceover"] is True
        assert blueprint["audio_summary"]["sfx_count"] == 0
        assert blueprint["pacing"]["cuts_per_minute"] >= 0.0
        assert blueprint["pacing"]["opening_cut_seconds"] == round(
            segments[0]["duration_seconds"], 2
        )
        assert blueprint["metadata"]["model"] == "gemini-3.5-flash-lite"
        assert blueprint["metadata"]["transcript_segments"] == 3

        # Re-run analysis: a new blueprint version is added, old versions stay.
        queued_again = client.post(f"/api/v1/references/{reference_id}/analyze", headers=headers)
        assert queued_again.status_code == 202
        assert queued_again.json()["job"]["id"] != queued.json()["job"]["id"]
        processed = asyncio.run(run_queue(_worker_settings(test_database_url), storage))
        assert processed >= 1
        latest = client.get(f"/api/v1/references/{reference_id}/blueprint", headers=headers).json()
        assert latest["version"] == 2
        previous_version = client.get(
            f"/api/v1/references/{reference_id}/blueprint?version=1", headers=headers
        )
        assert previous_version.status_code == 200
        assert previous_version.json()["version"] == 1
        first_blueprint_id = previous_version.json()["id"]
        missing_version = client.get(
            f"/api/v1/references/{reference_id}/blueprint?version=9", headers=headers
        )
        assert missing_version.status_code == 404

        # Rename and template flag through PATCH /blueprints/{id}.
        patched = client.patch(
            f"/api/v1/blueprints/{first_blueprint_id}",
            json={"name": "Money template", "is_template": True},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        patched_body = patched.json()
        assert patched_body["name"] == "Money template"
        assert patched_body["is_template"] is True
        assert patched_body["version"] == 1
        assert patched_body["blueprint"]["schema_version"] == "1.0"
        empty_patch = client.patch(
            f"/api/v1/blueprints/{first_blueprint_id}", json={}, headers=headers
        )
        assert empty_patch.status_code == 422
        bad_patch = client.patch(
            f"/api/v1/blueprints/{first_blueprint_id}",
            json={"name": "   "},
            headers=headers,
        )
        assert bad_patch.status_code == 422

        thumb = client.get(
            f"/api/v1/references/{reference_id}/thumbnail",
            headers=headers,
            follow_redirects=False,
        )
        assert thumb.status_code == 307
        assert thumb.headers["location"].startswith("https://storage.test/download/")
        proxy = client.get(
            f"/api/v1/references/{reference_id}/proxy",
            headers=headers,
            follow_redirects=False,
        )
        assert proxy.status_code == 307

        # Delete removes the row, blueprints and stored files.
        original_key = reference["original_storage_key"]
        proxy_key = reference["proxy_storage_key"]
        thumb_key = reference["thumbnail_storage_key"]
        deleted = client.delete(f"/api/v1/references/{reference_id}", headers=headers)
        assert deleted.status_code == 204
        assert original_key in storage.deleted
        assert proxy_key in storage.deleted
        assert thumb_key in storage.deleted
        assert client.get(f"/api/v1/references/{reference_id}", headers=headers).status_code == 404
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            remaining = conn.execute(
                "select count(*) from public.edit_blueprints where reference_video_id = %s",
                (reference_id,),
            ).fetchone()
            assert remaining is not None and remaining[0] == 0

        client.delete(f"/api/v1/projects/{project_id}", headers=headers)

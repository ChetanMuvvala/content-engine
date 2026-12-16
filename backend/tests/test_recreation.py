from __future__ import annotations

import asyncio
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app.db.repositories.footage import vector_literal
from app.main import create_app
from app.services import media
from app.services import recreation as recreation_service
from app.services import references as references_service
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)


def _blueprint(
    *,
    queries: list[str] | None = None,
    roles: list[str] | None = None,
    duration_each: float = 2.0,
    topic: str = "Reference topic",
) -> dict:
    count = len(queries or ["q0", "q1", "q2", "q3"])
    queries = queries or ["q0", "q1", "q2", "q3"]
    roles = roles or ["hook", "context", "insight", "cta"][:count]
    if len(roles) < count:
        roles = roles + ["other"] * (count - len(roles))
    measured = []
    for index in range(count):
        start = round(index * duration_each, 3)
        end = round(start + duration_each, 3)
        measured.append(
            {
                "index": index,
                "start_seconds": start,
                "end_seconds": end,
                "frame_path": None,
                "palette": ["#B00020", "#FFFFFF"],
                "brightness": 0.4,
                "face_count": 0,
                "subject": "unknown",
                "screen_position": "unknown",
                "headroom": None,
                "face_coverage": None,
                "shot_scale": None,
                "camera_motion": {"type": "static", "intensity": 0.0},
                "zoom": {"start_scale": 1.0, "end_scale": 1.08},
                "zoom_delta": 0.08,
                "motion_energy": 0.0,
            }
        )
    gemini_payload = {
        "summary": {
            "topic": topic,
            "hook": "A strong opening.",
            "conclusion": "A clear ending.",
            "structure": roles,
        },
        "segments": [
            {
                "index": index,
                "shot_type": "b_roll",
                "role": roles[index],
                "energy": "medium",
                "visual_query": f"visual query {index}",
                "semantic_query": queries[index],
                "must_include": [],
                "avoid": [],
                "captions_visible": False,
                "on_screen_text": [],
            }
            for index in range(count)
        ],
        "captions": {"present": False, "preset": "none", "uppercase": True, "summary": ""},
        "audio_summary": {"music_style": ""},
    }
    return references_service.build_blueprint(
        duration_seconds=count * duration_each,
        width=540,
        height=960,
        fps=24.0,
        orientation="portrait",
        title="Reference video",
        measured_segments=measured,
        gemini_result=gemini_payload,
        transcript=[],
        audio={"has_audio": False},
        model="test-model",
        generated_at="2026-12-16T00:00:00+00:00",
    )


def _insert_blueprint_fixture(
    database_url: str,
    user_id: object,
    project_id: str,
    blueprint_json: dict | None = None,
) -> tuple[str, str]:
    """Insert a ready reference video and blueprint row directly for API tests."""
    payload = blueprint_json or _blueprint()
    with psycopg.connect(database_url, autocommit=True) as conn:
        reference_row = conn.execute(
            """
            insert into public.reference_videos
              (user_id, project_id, title, platform, storage_location, original_storage_key,
               analysis_status, duration_seconds, width, height, orientation)
            values (%s, %s, 'Reference video', 'upload', 'supabase', 'refs/test-original.mp4',
                    'ready', 8.0, 540, 960, 'portrait')
            returning id
            """,
            (user_id, project_id),
        ).fetchone()
        assert reference_row is not None
        reference_id = str(reference_row[0])
        blueprint_row = conn.execute(
            """
            insert into public.edit_blueprints
              (user_id, reference_video_id, project_id, name, schema_version, version, status,
               blueprint)
            values (%s, %s, %s, 'Reference blueprint', '1.0', 1, 'ready', %s)
            returning id
            """,
            (user_id, reference_id, project_id, Jsonb(payload)),
        ).fetchone()
        assert blueprint_row is not None
        return reference_id, str(blueprint_row[0])


def _unit(dim: int, index: int) -> list[float]:
    vector = [0.0] * dim
    vector[index] = 1.0
    return vector


def test_recreation_scoring_and_timeline_build() -> None:
    assert recreation_service.output_canvas({"width": 540, "height": 960}) == {
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "aspect_ratio": "9:16",
        "background": "#0A0A0A",
    }
    assert recreation_service.output_canvas({"width": 1920, "height": 1080})["width"] == 1920
    assert recreation_service.output_canvas({"width": 1000, "height": 1000})["height"] == 1080
    assert recreation_service.preview_dimensions(
        {"width": 1080, "height": 1920}, 540
    ) == (540, 960)
    assert recreation_service.preview_dimensions(
        {"width": 1920, "height": 1080}, 540
    ) == (960, 540)

    assert recreation_service.select_in_out(2.0, 8.0, 10.0, 3.0) == (2.0, 5.0)
    assert recreation_service.select_in_out(0.0, 1.0, 10.0, 3.0) is None
    assert recreation_service.select_in_out(0.0, 4.0, 4.0, 4.0) == (0.0, 4.0)
    assert recreation_service.select_in_out(0.0, 4.0, 4.0, 4.4) is None
    assert recreation_service.duration_fit(4.0, 2.0) == 0.5
    assert recreation_service.duration_fit(None, 2.0) == 0.0
    assert recreation_service.clamp_similarity(-0.2) == 0.0

    # Identical text and visual signals, short unused footage scores highest.
    score = recreation_service.score_candidate(
        text_similarity=1.0,
        visual_similarity=1.0,
        has_visual=True,
        fit=0.5,
        unused=True,
    )
    assert score == pytest.approx(0.965, abs=0.001)
    used_score = recreation_service.score_candidate(
        text_similarity=1.0,
        visual_similarity=1.0,
        has_visual=True,
        fit=0.5,
        unused=False,
    )
    assert used_score < score
    text_only = recreation_service.score_candidate(
        text_similarity=1.0,
        visual_similarity=0.0,
        has_visual=False,
        fit=1.0,
        unused=True,
    )
    assert text_only == pytest.approx(1.0, abs=0.001)
    assert recreation_service.cosine_similarity([1.0, 0.0], [0.0, 1.0]) == 0.0

    blueprint = _blueprint(duration_each=2.0)
    candidate_a = {
        "candidate_id": "aaaa",
        "footage_id": "00000000-0000-0000-0000-000000000001",
        "scene_id": "00000000-0000-0000-0000-000000000011",
        "source_start_seconds": 0.0,
        "source_end_seconds": 2.0,
        "score": 0.9,
    }
    candidate_c = {
        **candidate_a,
        "candidate_id": "cccc",
        "footage_id": "00000000-0000-0000-0000-000000000003",
        "scene_id": "00000000-0000-0000-0000-000000000033",
        "source_start_seconds": 1.0,
        "source_end_seconds": 3.0,
    }
    candidate_low = {
        **candidate_a,
        "candidate_id": "dddd",
        "footage_id": "00000000-0000-0000-0000-000000000004",
        "source_start_seconds": 0.0,
        "source_end_seconds": 2.0,
        "score": 0.1,
    }
    segments = [
        {
            "segment_index": 0,
            "role": "hook",
            "duration_seconds": 2.0,
            "semantic_query": "q0",
            "visual_query": "v0",
            "selected_candidate_id": "aaaa",
            "missing": False,
            "reason": None,
            "best_score": 0.9,
            "candidates": [candidate_a],
        },
        {
            "segment_index": 1,
            "role": "context",
            "duration_seconds": 2.0,
            "semantic_query": "q1",
            "visual_query": "v1",
            "selected_candidate_id": None,
            "missing": True,
            "reason": "below_threshold",
            "best_score": 0.1,
            "candidates": [candidate_low],
        },
        {
            "segment_index": 2,
            "role": "insight",
            "duration_seconds": 2.0,
            "semantic_query": "q2",
            "visual_query": "v2",
            "selected_candidate_id": "cccc",
            "missing": False,
            "reason": None,
            "best_score": 0.8,
            "candidates": [candidate_c],
        },
        {
            "segment_index": 3,
            "role": "cta",
            "duration_seconds": 2.0,
            "semantic_query": "q3",
            "visual_query": "v3",
            "selected_candidate_id": None,
            "missing": True,
            "reason": "no_candidates",
            "best_score": None,
            "candidates": [],
        },
    ]
    timeline = recreation_service.build_timeline(
        blueprint,
        segments,
        content_item_id="00000000-0000-0000-0000-0000000000aa",
        blueprint_id="00000000-0000-0000-0000-0000000000bb",
        blueprint_version=1,
        reference_video_id="00000000-0000-0000-0000-0000000000cc",
    )
    assert timeline["schema_version"] == "1.0"
    assert timeline["canvas"] == {
        "width": 1080,
        "height": 1920,
        "fps": 30.0,
        "aspect_ratio": "9:16",
        "background": "#0A0A0A",
    }
    assert timeline["duration_seconds"] == 4.0
    clips = timeline["clips"]
    assert [clip["id"] for clip in clips] == ["clip_1", "clip_2"]
    assert clips[0]["timeline_start_seconds"] == 0.0
    assert clips[0]["timeline_end_seconds"] == 2.0
    assert clips[1]["timeline_start_seconds"] == 2.0
    assert clips[1]["timeline_end_seconds"] == 4.0
    assert clips[0]["source"]["footage_id"] == candidate_a["footage_id"]
    assert clips[0]["source"]["source_start_seconds"] == 0.0
    assert clips[0]["source"]["source_end_seconds"] == 2.0
    assert clips[1]["source"]["footage_id"] == candidate_c["footage_id"]
    assert clips[1]["source"]["source_start_seconds"] == 1.0
    assert clips[1]["source"]["source_end_seconds"] == 3.0
    assert clips[0]["zoom"] == [
        {"at_seconds": 0.0, "scale": 1.0},
        {"at_seconds": 2.0, "scale": 1.08},
    ]
    assert clips[0]["volume"] == 1.0
    assert clips[0]["transition_out"] == {"type": "cut", "duration_seconds": 0.0}
    assert [item["segment_index"] for item in timeline["missing_segments"]] == [1, 3]
    assert timeline["missing_segments"][0]["reason"] == "below_threshold"
    assert timeline["missing_segments"][1]["reason"] == "no_candidates"
    assert timeline["audio"]["voice_source"] == "clip_original"
    assert timeline["audio"]["music"]["storage_key"] is None
    assert timeline["brand"] == {"brand_kit_id": None, "applied": []}
    assert timeline["metadata"]["blueprint_id"] == "00000000-0000-0000-0000-0000000000bb"
    assert timeline["metadata"]["blueprint_version"] == 1
    assert timeline["metadata"]["created_by"] == "build_timeline"

    # No selections at all returns an empty timeline.
    none_selected = recreation_service.build_timeline(
        blueprint,
        [
            {**segment, "selected_candidate_id": None, "missing": True, "reason": "no_candidates"}
            for segment in segments
        ],
    )
    assert none_selected == {}
    assert recreation_service.build_timeline(blueprint, []) == {}
    bad_clip = dict(clips[0])
    bad_clip["source"] = {**clips[0]["source"], "source_end_seconds": 0.0}
    with pytest.raises(recreation_service.TimelineError):
        recreation_service.validate_timeline({**timeline, "clips": [bad_clip]})
    with pytest.raises(recreation_service.TimelineError):
        recreation_service.validate_timeline({})

    # Manual selection fills the missing segment and changes status inputs.
    refreshed = recreation_service.refresh_matches(
        {
            "segments": segments,
            "matched_count": 2,
            "missing_count": 2,
            "notes": [],
        },
        {1: "dddd"},
    )
    assert refreshed["missing_count"] == 1
    assert refreshed["matched_count"] == 3
    assert refreshed["segments"][1]["selected_candidate_id"] == "dddd"
    assert refreshed["segments"][1]["missing"] is False
    assert refreshed["segments"][1]["reason"] is None
    rebuilt = recreation_service.build_timeline(blueprint, refreshed["segments"])
    assert len(rebuilt["clips"]) == 3
    assert rebuilt["duration_seconds"] == 6.0
    assert [item["segment_index"] for item in rebuilt["missing_segments"]] == [3]
    with pytest.raises(recreation_service.TimelineError):
        recreation_service.refresh_matches({"segments": segments}, {1: "nope"})
    cleared = recreation_service.refresh_matches({"segments": segments}, {0: None})
    assert cleared["missing_count"] == 3
    assert cleared["segments"][0]["reason"] == "not_selected"


def test_content_api_validation(storage_client, client, create_auth_user, test_database_url) -> None:
    api, storage = storage_client
    _, token = create_auth_user()
    headers = auth_headers(token)
    user_id = api.get("/api/v1/me", headers=headers).json()["id"]
    project_id = api.post(
        "/api/v1/projects", json={"name": "Recreation"}, headers=headers
    ).json()["id"]
    other_project_id = api.post(
        "/api/v1/projects", json={"name": "Other"}, headers=headers
    ).json()["id"]
    reference_id, blueprint_id = _insert_blueprint_fixture(
        test_database_url, user_id, project_id
    )

    # Bad create requests.
    assert api.post("/api/v1/content", json={}, headers=headers).status_code == 422
    assert (
        api.post(
            "/api/v1/content",
            json={"project_id": project_id},
            headers=headers,
        ).status_code
        == 422
    )
    missing_project = api.post(
        "/api/v1/content",
        json={"project_id": "00000000-0000-0000-0000-000000000000", "blueprint_id": blueprint_id},
        headers=headers,
    )
    assert missing_project.status_code == 404
    missing_blueprint = api.post(
        "/api/v1/content",
        json={
            "project_id": project_id,
            "blueprint_id": "00000000-0000-0000-0000-000000000000",
        },
        headers=headers,
    )
    assert missing_blueprint.status_code == 404
    wrong_project = api.post(
        "/api/v1/content",
        json={"project_id": other_project_id, "blueprint_id": blueprint_id},
        headers=headers,
    )
    assert wrong_project.status_code == 409
    assert wrong_project.json()["error"]["code"] == "project_mismatch"

    created = api.post(
        "/api/v1/content",
        json={"project_id": project_id, "reference_video_id": reference_id},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    content = created.json()
    content_id = content["id"]
    assert content["title"] == "Reference blueprint"
    assert content["status"] == "draft"
    assert content["timeline"] == {}
    assert content["blueprint_id"] == blueprint_id
    assert content["reference_video_id"] == reference_id
    assert content["metadata"]["blueprint_version"] == 1
    assert content["matches"] is None
    assert content["latest_render"] is None
    assert content["job"] is None

    by_blueprint = api.post(
        "/api/v1/content",
        json={"project_id": project_id, "blueprint_id": blueprint_id, "title": "  My edit  "},
        headers=headers,
    )
    assert by_blueprint.status_code == 201, by_blueprint.text
    assert by_blueprint.json()["title"] == "My edit"
    second_id = by_blueprint.json()["id"]

    listed = api.get(f"/api/v1/content?project_id={project_id}", headers=headers)
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 2
    assert {item["id"] for item in body["items"]} == {content_id, second_id}

    one = api.get(f"/api/v1/content/{content_id}", headers=headers)
    assert one.status_code == 200
    assert one.json()["id"] == content_id
    assert (
        api.get(
            "/api/v1/content/00000000-0000-0000-0000-000000000000", headers=headers
        ).status_code
        == 404
    )

    # Updates.
    renamed = api.patch(
        f"/api/v1/content/{content_id}", json={"title": "Renamed edit"}, headers=headers
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["title"] == "Renamed edit"
    empty_patch = api.patch(f"/api/v1/content/{content_id}", json={}, headers=headers)
    assert empty_patch.status_code == 422
    blank_title = api.patch(
        f"/api/v1/content/{content_id}", json={"title": "   "}, headers=headers
    )
    assert blank_title.status_code == 422
    no_matches = api.patch(
        f"/api/v1/content/{content_id}",
        json={"selections": [{"segment_index": 0, "candidate_id": "aaaa"}]},
        headers=headers,
    )
    assert no_matches.status_code == 409
    assert no_matches.json()["error"]["code"] == "matches_not_ready"
    no_selection_body = api.patch(
        f"/api/v1/content/{content_id}", json={"selections": []}, headers=headers
    )
    assert no_selection_body.status_code == 422

    # Renders before any match.
    renders_empty = api.get(f"/api/v1/content/{second_id}/renders", headers=headers)
    assert renders_empty.status_code == 200
    assert renders_empty.json() == {"items": [], "total": 0}
    render_unready = api.post(
        f"/api/v1/content/{second_id}/render", json={"preview": True}, headers=headers
    )
    assert render_unready.status_code == 409
    assert render_unready.json()["error"]["code"] == "timeline_not_ready"
    assert (
        api.post(
            "/api/v1/content/00000000-0000-0000-0000-000000000000/render",
            json={},
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        api.get(
            "/api/v1/content/00000000-0000-0000-0000-000000000000/renders",
            headers=headers,
        ).status_code
        == 404
    )
    assert (
        api.post(
            "/api/v1/renders/00000000-0000-0000-0000-000000000000/retry",
            headers=headers,
        ).status_code
        == 404
    )

    # Matching is unavailable without object storage.
    no_storage = client.post(f"/api/v1/content/{content_id}/match", headers=headers)
    assert no_storage.status_code == 503
    assert no_storage.json()["error"]["code"] == "storage_not_configured"
    assert second_id in api.get(f"/api/v1/content?project_id={project_id}", headers=headers).text

    # Queue a match and check deduplication and busy state.
    queued = api.post(f"/api/v1/content/{content_id}/match", headers=headers)
    assert queued.status_code == 202, queued.text
    job = queued.json()["job"]
    assert job["kind"] == "match_footage"
    assert job["status"] == "queued"
    duplicate = api.post(f"/api/v1/content/{content_id}/match", headers=headers)
    assert duplicate.status_code == 202
    assert duplicate.json()["job"]["id"] == job["id"]
    after_queue = api.get(f"/api/v1/content/{content_id}", headers=headers).json()
    assert after_queue["status"] == "matching"
    assert after_queue["job"]["kind"] == "match_footage"
    busy_patch = api.patch(
        f"/api/v1/content/{content_id}",
        json={"selections": [{"segment_index": 0, "candidate_id": None}]},
        headers=headers,
    )
    assert busy_patch.status_code == 409
    assert busy_patch.json()["error"]["code"] == "matches_not_ready" or busy_patch.json()["error"]["code"] == "content_busy"
    busy_render = api.post(
        f"/api/v1/content/{content_id}/render", json={}, headers=headers
    )
    assert busy_render.status_code == 409
    assert busy_render.json()["error"]["code"] == "content_busy"
    # Cancelling the queued job leaves the cleanup endpoints usable.
    assert (
        api.post(f"/api/v1/jobs/{job['id']}/cancel", headers=headers).status_code == 200
    )

    for item_id in (content_id, second_id):
        deleted = api.delete(f"/api/v1/content/{item_id}", headers=headers)
        assert deleted.status_code == 204
    assert api.get(f"/api/v1/content/{content_id}", headers=headers).status_code == 404
    assert storage.deleted == []
    api.delete(f"/api/v1/projects/{project_id}", headers=headers)
    api.delete(f"/api/v1/projects/{other_project_id}", headers=headers)


class FakeEmbeddings:
    """Deterministic embedding double: one fixed vector per call position."""

    def __init__(self, text_vectors: list[list[float]], image_vectors: list[list[float]]) -> None:
        self.text_vectors = text_vectors
        self.image_vectors = image_vectors
        self.text_calls: list[list[str]] = []
        self.image_calls: list[int] = []

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        self.text_calls.append(list(texts))
        return [list(vector) for vector in self.text_vectors[: len(texts)]]

    def embed_images(self, paths: list[Path]) -> list[list[float]]:
        self.image_calls.append(len(paths))
        return [list(vector) for vector in self.image_vectors[: len(paths)]]


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for recreation flow tests")
def test_match_and_render_flow(
    create_auth_user, test_database_url, tmp_path, monkeypatch
) -> None:
    app = create_app(
        make_settings(
            database_url=test_database_url,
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
            "/api/v1/projects", json={"name": "Recreation flow"}, headers=headers
        ).json()["id"]
        blueprint_json = _blueprint()
        reference_id, blueprint_id = _insert_blueprint_fixture(
            test_database_url, user_id, project_id, blueprint_json
        )
        reference_video = tmp_path / "reference.mp4"
        make_video(reference_video, duration=8.0, width=540, height=960, fps=24, audio="tone")
        reference_bytes = reference_video.read_bytes()
        storage.objects["refs/test-original.mp4"] = reference_bytes
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            conn.execute(
                "update public.reference_videos set proxy_storage_key = 'refs/test-proxy.mp4' "
                "where id = %s",
                (reference_id,),
            )
        storage.objects["refs/test-proxy.mp4"] = reference_bytes

        # Three ready portrait footage clips with scenes and embeddings.
        footage_bytes: dict[str, bytes] = {}
        footage_ids: list[str] = []
        scene_ids: list[str] = []
        for index in range(3):
            clip_path = tmp_path / f"clip_{index}.mp4"
            make_video(
                clip_path,
                duration=4.0,
                width=540,
                height=960,
                fps=24,
                audio="tone" if index != 2 else None,
            )
            key = f"projects/{project_id}/originals/clip_{index}.mp4"
            footage_bytes[key] = clip_path.read_bytes()
            storage.objects[key] = footage_bytes[key]
            with psycopg.connect(test_database_url, autocommit=True) as conn:
                footage_row = conn.execute(
                    """
                    insert into public.footage_assets
                      (user_id, project_id, source_type, filename, title, mime_type, size_bytes,
                       storage_location, original_storage_key, duration_seconds, width, height, fps,
                       orientation, status, metadata)
                    values (%s, %s, 'upload', %s, %s, 'video/mp4', %s, 'supabase', %s, 4.0,
                            540, 960, 24.0, 'portrait', 'ready', %s)
                    returning id
                    """,
                    (
                        user_id,
                        project_id,
                        f"clip_{index}.mp4",
                        f"Own clip {index}",
                        len(footage_bytes[key]),
                        key,
                        Jsonb({"has_audio": index != 2}),
                    ),
                ).fetchone()
                assert footage_row is not None
                footage_id = str(footage_row[0])
                footage_ids.append(footage_id)
                scene_row = conn.execute(
                    """
                    insert into public.footage_scenes
                      (user_id, footage_id, scene_index, start_seconds, end_seconds)
                    values (%s, %s, 0, 0.0, 4.0)
                    returning id
                    """,
                    (user_id, footage_id),
                ).fetchone()
                assert scene_row is not None
                scene_id = str(scene_row[0])
                scene_ids.append(scene_id)
                conn.execute(
                    "insert into public.footage_embeddings (footage_id, user_id, model, embedding) "
                    "values (%s, %s, 'test-text-model', %s::vector)",
                    (footage_id, user_id, vector_literal(_unit(384, index))),
                )
                conn.execute(
                    "insert into public.scene_embeddings "
                    "(scene_id, footage_id, user_id, model, embedding) "
                    "values (%s, %s, %s, 'test-image-model', %s::vector)",
                    (scene_id, footage_id, user_id, vector_literal(_unit(512, index))),
                )

        # Segment 3 has an orthogonal query, so no clip reaches the threshold.
        fake_embeddings = FakeEmbeddings(
            text_vectors=[
                _unit(384, 0),
                _unit(384, 1),
                _unit(384, 2),
                _unit(384, 200),
            ],
            image_vectors=[
                _unit(512, 0),
                _unit(512, 1),
                _unit(512, 2),
                _unit(512, 300),
            ],
        )
        worker_settings = make_settings(
            database_url=test_database_url,
            ffmpeg_binary=TEST_FFMPEG,
            ffprobe_binary=TEST_FFPROBE,
            job_backoff_seconds=0.0,
            worker_poll_interval=0.05,
            embeddings_enabled=True,
            gemini_api_key=None,
            match_candidates=8,
            match_min_score=0.35,
        )

        created = client.post(
            "/api/v1/content",
            json={"project_id": project_id, "reference_video_id": reference_id},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        content_id = created.json()["id"]

        queued = client.post(f"/api/v1/content/{content_id}/match", headers=headers)
        assert queued.status_code == 202, queued.text
        match_job_id = queued.json()["job"]["id"]
        processed = asyncio.run(
            run_queue(worker_settings, storage, embeddings=fake_embeddings)
        )
        assert processed >= 1

        assert len(fake_embeddings.text_calls) == 1
        assert fake_embeddings.text_calls[0] == ["q0", "q1", "q2", "q3"]
        assert fake_embeddings.image_calls == [4]

        job = client.get(f"/api/v1/jobs/{match_job_id}", headers=headers).json()
        assert job["status"] == "succeeded", job.get("error")
        assert job["result"]["matched_count"] == 3
        assert job["result"]["missing_count"] == 1
        assert job["result"]["clips"] == 3
        assert job["result"]["timeline_duration_seconds"] == 6.0

        content = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert content["status"] == "draft", content.get("error")
        assert content["error"] is None
        matches = content["matches"]
        assert matches["matched_count"] == 3
        assert matches["missing_count"] == 1
        assert matches["text_model"] == worker_settings.embedding_text_model
        assert matches["image_model"] == worker_settings.embedding_image_model
        assert len(matches["segments"]) == 4
        selected_ids = [seg["selected_candidate_id"] for seg in matches["segments"]]
        assert selected_ids[:3] == [
            recreation_service.candidate_id(footage_ids[index], scene_ids[index])
            for index in range(3)
        ]
        assert selected_ids[3] is None
        missing_segment = matches["segments"][3]
        assert missing_segment["missing"] is True
        assert missing_segment["reason"] == "below_threshold"
        assert missing_segment["best_score"] is not None
        assert missing_segment["best_score"] < 0.35
        assert len(missing_segment["candidates"]) >= 1
        assert matches["segments"][0]["candidates"][0]["score"] > 0.9
        assert matches["segments"][0]["candidates"][0]["source_end_seconds"] == 2.0
        assert matches["segments"][0]["role"] == "hook"

        timeline = content["timeline"]
        assert timeline["duration_seconds"] == 6.0
        assert [clip["source"]["footage_id"] for clip in timeline["clips"]] == footage_ids
        assert [item["segment_index"] for item in timeline["missing_segments"]] == [3]
        assert timeline["metadata"]["blueprint_id"] == blueprint_id
        assert timeline["metadata"]["content_item_id"] == content_id

        # Pick a below-threshold candidate manually to complete the timeline.
        manual_candidate = missing_segment["candidates"][0]["candidate_id"]
        patched = client.patch(
            f"/api/v1/content/{content_id}",
            json={"selections": [{"segment_index": 3, "candidate_id": manual_candidate}]},
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        patched_body = patched.json()
        assert patched_body["status"] == "ready_to_render"
        assert patched_body["matches"]["missing_count"] == 0
        assert len(patched_body["timeline"]["clips"]) == 4
        assert patched_body["timeline"]["duration_seconds"] == 8.0
        assert patched_body["timeline"]["missing_segments"] == []
        assert patched_body["timeline"]["clips"][3]["source"]["footage_id"] in footage_ids

        bad_selection = client.patch(
            f"/api/v1/content/{content_id}",
            json={"selections": [{"segment_index": 0, "candidate_id": "not-real"}]},
            headers=headers,
        )
        assert bad_selection.status_code == 422
        bad_index = client.patch(
            f"/api/v1/content/{content_id}",
            json={"selections": [{"segment_index": 9, "candidate_id": None}]},
            headers=headers,
        )
        assert bad_index.status_code == 422

        # Render a preview.
        render_queued = client.post(
            f"/api/v1/content/{content_id}/render",
            json={"preview": True},
            headers=headers,
        )
        assert render_queued.status_code == 202, render_queued.text
        render_body = render_queued.json()
        preview_id = render_body["render"]["id"]
        assert render_body["render"]["status"] == "queued"
        assert render_body["render"]["render_options"] == {
            "preview": True,
            "width": 540,
            "height": 960,
            "fps": 30.0,
            "crf": 28,
        }
        assert render_body["job"]["kind"] == "render_video"
        duplicate_render = client.post(
            f"/api/v1/content/{content_id}/render",
            json={"preview": True},
            headers=headers,
        )
        assert duplicate_render.status_code == 409
        assert duplicate_render.json()["error"]["code"] == "content_busy"

        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 1
        content = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert content["status"] == "review", content.get("error")
        assert content["error"] is None
        assert content["thumbnail_storage_key"]
        renders = client.get(
            f"/api/v1/content/{content_id}/renders", headers=headers
        ).json()
        assert renders["total"] == 1
        preview = renders["items"][0]
        assert preview["id"] == preview_id
        assert preview["status"] == "ready"
        assert preview["progress"] == 100
        assert preview["error"] is None
        assert preview["job"]["status"] == "succeeded"
        assert preview["duration_seconds"] == pytest.approx(8.0, abs=0.3)
        assert preview["size_bytes"] > 0
        assert preview["output_storage_key"] in storage.objects
        assert preview["thumbnail_storage_key"] in storage.objects
        assert content["latest_render"]["id"] == preview_id

        output_check = tmp_path / "preview_out.mp4"
        output_check.write_bytes(storage.objects[preview["output_storage_key"]])
        probe = media.probe_video(output_check, ffprobe_binary=TEST_FFPROBE)
        assert probe["width"] == 540 and probe["height"] == 960
        assert probe["has_audio"] is True
        assert probe["duration_seconds"] == pytest.approx(8.0, abs=0.3)

        video_redirect = client.get(
            f"/api/v1/renders/{preview_id}/video", headers=headers, follow_redirects=False
        )
        assert video_redirect.status_code == 307
        assert video_redirect.headers["location"].startswith("https://storage.test/download/")
        thumb_redirect = client.get(
            f"/api/v1/renders/{preview_id}/thumbnail",
            headers=headers,
            follow_redirects=False,
        )
        assert thumb_redirect.status_code == 307

        # Render the final format (1080x1920).
        final_queued = client.post(
            f"/api/v1/content/{content_id}/render", json={}, headers=headers
        )
        assert final_queued.status_code == 202, final_queued.text
        final_id = final_queued.json()["render"]["id"]
        assert final_queued.json()["render"]["render_options"]["preview"] is False
        assert final_queued.json()["render"]["render_options"]["width"] == 1080
        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 1
        renders = client.get(
            f"/api/v1/content/{content_id}/renders", headers=headers
        ).json()
        assert renders["total"] == 2
        final = next(item for item in renders["items"] if item["id"] == final_id)
        assert final["status"] == "ready"
        final_check = tmp_path / "final_out.mp4"
        final_check.write_bytes(storage.objects[final["output_storage_key"]])
        probe = media.probe_video(final_check, ffprobe_binary=TEST_FFPROBE)
        assert probe["width"] == 1080 and probe["height"] == 1920
        assert probe["has_audio"] is True

        # A missing source file fails the render, then retry succeeds after restore.
        source_key = f"projects/{project_id}/originals/clip_0.mp4"
        saved_source = storage.objects.pop(source_key)
        failing = client.post(
            f"/api/v1/content/{content_id}/render", json={"preview": True}, headers=headers
        )
        assert failing.status_code == 202, failing.text
        failing_id = failing.json()["render"]["id"]
        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 3
        renders = client.get(
            f"/api/v1/content/{content_id}/renders", headers=headers
        ).json()
        failed_render = next(item for item in renders["items"] if item["id"] == failing_id)
        assert failed_render["status"] == "failed"
        assert failed_render["error"] and "Object not found" in failed_render["error"]
        assert failed_render["job"]["status"] == "failed"
        failed_content = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert failed_content["status"] == "failed"
        assert failed_content["error"]
        retry_not_ready = client.post(
            f"/api/v1/renders/{preview_id}/retry", headers=headers
        )
        assert retry_not_ready.status_code == 409
        assert retry_not_ready.json()["error"]["code"] == "render_not_failed"

        storage.objects[source_key] = saved_source
        retried = client.post(f"/api/v1/renders/{failing_id}/retry", headers=headers)
        assert retried.status_code == 202, retried.text
        assert retried.json()["job"]["kind"] == "render_video"
        assert retried.json()["render"]["status"] == "queued"
        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 1
        renders = client.get(
            f"/api/v1/content/{content_id}/renders", headers=headers
        ).json()
        retried_render = next(item for item in renders["items"] if item["id"] == failing_id)
        assert retried_render["status"] == "ready"
        assert retried_render["error"] is None
        recovered = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert recovered["status"] == "review"

        # Matching again handles a missing reference video gracefully (text-only).
        storage.objects.pop("refs/test-proxy.mp4")
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            conn.execute(
                "update public.reference_videos set original_storage_key = null where id = %s",
                (reference_id,),
            )
        rematch = client.post(f"/api/v1/content/{content_id}/match", headers=headers)
        assert rematch.status_code == 202, rematch.text
        fake_embeddings.image_calls.clear()
        fake_embeddings.image_vectors = []
        processed = asyncio.run(
            run_queue(worker_settings, storage, embeddings=fake_embeddings)
        )
        assert processed >= 1
        rematched = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert rematched["status"] in ("draft", "ready_to_render")
        assert any(
            "visual matching was skipped" in note
            for note in rematched["matches"]["notes"]
        )

        # Deletion removes the content item, renders and stored render files.
        keys_before = set(storage.objects.keys())
        deleted = client.delete(f"/api/v1/content/{content_id}", headers=headers)
        assert deleted.status_code == 204
        assert client.get(f"/api/v1/content/{content_id}", headers=headers).status_code == 404
        removed = keys_before - set(storage.objects.keys())
        assert any("renders" in key for key in removed)
        assert any("thumbnail" in key for key in removed)
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            render_rows = conn.execute(
                "select count(*) from public.renders where content_item_id = %s",
                (content_id,),
            ).fetchone()
            assert render_rows is not None and render_rows[0] == 0

        client.delete(f"/api/v1/projects/{project_id}", headers=headers)

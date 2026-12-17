from __future__ import annotations

from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.schemas.recreation import TimelineDocument
from app.services import styles as styles_service
from tests.conftest import auth_headers


def _timeline() -> dict:
    return {
        "schema_version": "1.0",
        "duration_seconds": 2.0,
        "canvas": {
            "width": 1080,
            "height": 1920,
            "fps": 30.0,
            "aspect_ratio": "9:16",
            "background": "#0A0A0A",
        },
        "tracks": [{"id": "video_main", "type": "video"}],
        "clips": [
            {
                "id": "clip_1",
                "track_id": "video_main",
                "source": {
                    "type": "footage",
                    "footage_id": "00000000-0000-0000-0000-000000000001",
                    "scene_id": None,
                    "storage_location": "supabase",
                    "storage_key": None,
                    "source_start_seconds": 0.0,
                    "source_end_seconds": 2.0,
                },
                "timeline_start_seconds": 0.0,
                "timeline_end_seconds": 2.0,
                "fit": "cover",
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0},
                "zoom": [],
                "speed": 1.0,
                "volume": 1.0,
                "transition_out": {"type": "cut", "duration_seconds": 0.0},
            }
        ],
        "captions": {"style": {}, "segments": []},
        "overlays": [],
        "audio": {},
        "brand": {"brand_kit_id": None, "applied": []},
        "missing_segments": [],
        "metadata": {},
    }


def test_style_registry_matches_the_kits() -> None:
    response = styles_service.list_styles()
    assert response.total == 10
    assert len(response.items) == 10
    ids = [item.id for item in response.items]
    assert len(set(ids)) == 10
    by_id = {item.id: item for item in response.items}

    talking = [item for item in response.items if item.family.value == "talking_head"]
    tof = [item for item in response.items if item.family.value == "tof"]
    assert len(talking) == 8
    assert {item.id for item in tof} == {"gym-edits", "vlog-edits"}

    expected_videos = {
        "amethyst",
        "cortex",
        "eclipse",
        "lightbox",
        "gym-edits",
        "vlog-edits",
    }
    for style_id in expected_videos:
        item = by_id[style_id]
        assert item.preview.sample_kind == "reference_video"
        assert item.preview.has_reference_video is True
        assert item.preview.has_poster is True
        assert item.preview.duration_seconds is not None
        assert item.preview.width and item.preview.height
        assert styles_service.reference_video_path(style_id).is_file()
        assert styles_service.poster_path(style_id).is_file()

    for style_id in {"papercut", "skylight", "graphite", "hyperframes"}:
        item = by_id[style_id]
        assert item.preview.sample_kind == "none"
        assert item.preview.has_reference_video is False
        assert item.preview.has_poster is False
        assert item.preview.duration_seconds is None

    for item in response.items:
        assert item.built is True
        assert item.preview.live_preview is True
        assert item.preview.live_preview_seconds == 4.0
        assert item.preview.live_preview_max_edge == 540
        assert item.features
        assert item.inputs

    assert by_id["cortex"].engine.value == "python"
    assert by_id["gym-edits"].engine.value == "python"
    assert by_id["graphite"].engine.value == "hyperframes"
    assert by_id["hyperframes"].source == "Freebuff account skill: hyperframes"

    with pytest.raises(styles_service.StyleNotFound):
        styles_service.get_style("missing")
    with pytest.raises(styles_service.StylePreviewUnavailable):
        styles_service.reference_video_path("papercut")
    with pytest.raises(styles_service.StylePreviewUnavailable):
        styles_service.poster_path("papercut")


def test_timeline_schema_1_1_requires_style() -> None:
    legacy = _timeline()
    parsed = TimelineDocument.model_validate(legacy)
    assert parsed.schema_version == "1.0"
    assert parsed.style is None

    styled = deepcopy(legacy)
    styled["schema_version"] = "1.1"
    styled["style"] = {
        "id": "graphite",
        "family": "talking_head",
        "engine": "hyperframes",
        "params": {"card_every_seconds": 2.0},
    }
    parsed_v11 = TimelineDocument.model_validate(styled)
    assert parsed_v11.schema_version == "1.1"
    assert parsed_v11.style is not None
    assert parsed_v11.style.id == "graphite"
    assert parsed_v11.style.params == {"card_every_seconds": 2.0}
    assert parsed_v11.model_dump(mode="json")["style"]["family"] == "talking_head"

    missing_style = deepcopy(legacy)
    missing_style["schema_version"] = "1.1"
    with pytest.raises(ValidationError, match="requires a style block"):
        TimelineDocument.model_validate(missing_style)

    legacy_with_style = deepcopy(legacy)
    legacy_with_style["style"] = styled["style"]
    with pytest.raises(ValidationError, match="requires schema_version 1.1"):
        TimelineDocument.model_validate(legacy_with_style)

    bad_family = deepcopy(styled)
    bad_family["style"] = {**styled["style"], "family": "unknown"}
    with pytest.raises(ValidationError):
        TimelineDocument.model_validate(bad_family)


def test_styles_api_and_media(client, create_auth_user) -> None:
    _, token = create_auth_user()
    headers = auth_headers(token)

    assert client.get("/api/v1/styles").status_code == 401

    listed = client.get("/api/v1/styles", headers=headers)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert body["total"] == 10
    by_id = {item["id"]: item for item in body["items"]}
    assert by_id["amethyst"]["preview"]["sample_kind"] == "reference_video"
    assert by_id["amethyst"]["preview"]["live_preview"] is True
    assert by_id["gym-edits"]["preview"]["live_preview"] is True
    assert by_id["graphite"]["built"] is True
    assert by_id["cortex"]["built"] is True
    assert by_id["hyperframes"]["built"] is True
    assert by_id["graphite"]["preview"]["live_preview"] is True
    assert by_id["papercut"]["preview"]["sample_kind"] == "none"
    assert by_id["papercut"]["preview"]["has_reference_video"] is False

    video = client.get("/api/v1/styles/amethyst/preview", headers=headers)
    assert video.status_code == 200
    assert video.headers["content-type"].startswith("video/mp4")
    assert len(video.content) > 1000
    assert video.content[4:8] == b"ftyp"

    partial = client.get(
        "/api/v1/styles/amethyst/preview",
        headers={**headers, "Range": "bytes=0-99"},
    )
    assert partial.status_code in (200, 206)
    if partial.status_code == 206:
        assert len(partial.content) == 100
        assert partial.headers["content-range"].startswith("bytes 0-99/")
    else:
        assert len(partial.content) > 1000

    missing_clip = client.get("/api/v1/styles/papercut/preview", headers=headers)
    assert missing_clip.status_code == 404
    assert missing_clip.json()["error"]["code"] == "preview_unavailable"

    unknown = client.get("/api/v1/styles/nope/preview", headers=headers)
    assert unknown.status_code == 404
    assert unknown.json()["error"]["code"] == "style_not_found"

    poster = client.get("/api/v1/styles/amethyst/poster", headers=headers)
    assert poster.status_code == 200
    assert poster.headers["content-type"].startswith("image/jpeg")
    assert poster.content[:2] == b"\xff\xd8"

    no_poster = client.get("/api/v1/styles/papercut/poster", headers=headers)
    assert no_poster.status_code == 404
    assert no_poster.json()["error"]["code"] == "poster_unavailable"

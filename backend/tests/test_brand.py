from __future__ import annotations

import asyncio
from io import BytesIO
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from psycopg.types.json import Jsonb

from app.main import create_app
from app.schemas.brand import BrandKitSettings
from app.services import brand as brand_service
from app.services import media
from app.services import recreation as recreation_service
from app.services import studio as studio_service
from tests.conftest import auth_headers, make_settings
from tests.helpers import (
    TEST_FFMPEG,
    TEST_FFPROBE,
    InMemoryStorage,
    ffmpeg_available,
    make_video,
    run_queue,
)
from tests.test_recreation import _blueprint, _insert_blueprint_fixture


def _png_bytes(size: tuple[int, int] = (160, 160), color: tuple[int, int, int, int] = (124, 58, 237, 255)) -> bytes:
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, size[0] - 8, size[1] - 8), fill=color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _kit_settings(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "colors": {"primary": "#112233", "highlight": "#00FF66"},
        "caption_style": {
            "preset": "bold_block",
            "font_family": "DejaVu Sans",
            "font_size": 60,
            "font_weight": 800,
            "color": "#FFFFFF",
            "stroke_color": "#000000",
            "stroke_width": 4,
            "background": "#101010",
            "highlight_color": "#00FF66",
            "uppercase": True,
            "max_words_per_line": 3,
        },
        "text_position": {"x": 0.5, "y": 0.75, "anchor": "center"},
        "default_format": {"aspect_ratio": "9:16", "fps": 30, "background": "#050505"},
        "editing_style": {"default_transition": "fade", "transition_duration": 0.2},
    }
    base.update(overrides)
    return base


def test_brand_timeline_apply_and_studio_edits() -> None:
    settings = BrandKitSettings.model_validate(_kit_settings()).model_dump(mode="json")
    kit_id = "11111111-1111-4111-8111-111111111111"
    logo_id = "22222222-2222-4222-8222-222222222222"
    watermark_id = "33333333-3333-4333-8333-333333333333"
    intro_id = "44444444-4444-4444-8444-444444444444"
    outro_id = "55555555-5555-4555-8555-555555555555"
    settings["logo"] = {
        "enabled": True,
        "asset_id": logo_id,
        "position": {"x": 0.08, "y": 0.07, "anchor": "top_left"},
        "width": 0.18,
        "opacity": 1.0,
    }
    settings["watermark"] = {
        "enabled": True,
        "asset_id": watermark_id,
        "position": {"x": 0.92, "y": 0.06, "anchor": "top_right"},
        "width": 0.16,
        "opacity": 0.85,
    }
    settings["intro_outro"] = {
        "intro_asset_id": intro_id,
        "outro_asset_id": outro_id,
        "use_intro": True,
        "use_outro": True,
    }
    assets = [
        {"id": logo_id, "kind": "logo", "storage_key": "brand/logo.png", "name": "Logo"},
        {"id": watermark_id, "kind": "watermark", "storage_key": "brand/wm.png", "name": "WM"},
        {"id": intro_id, "kind": "intro", "storage_key": "brand/intro.mp4", "name": "Intro"},
        {"id": outro_id, "kind": "outro", "storage_key": "brand/outro.mp4", "name": "Outro"},
    ]

    blueprint = _blueprint()
    blueprint["segments"][0]["on_screen_text"] = [
        {
            "text": "STOP DOING THIS",
            "role": "hook",
            "position": {"x": 0.5, "y": 0.7},
            "animation": "pop",
            "start_seconds": 0.1,
            "end_seconds": 1.2,
        }
    ]
    footage_id = "66666666-6666-4666-8666-666666666666"
    candidates = [
        {
            "candidate_id": footage_id,
            "footage_id": footage_id,
            "scene_id": None,
            "source_start_seconds": 0.0,
            "source_end_seconds": 2.0,
            "score": 0.9,
        }
        for _ in range(4)
    ]
    segments = [
        {
            "segment_index": index,
            "role": "hook",
            "duration_seconds": 2.0,
            "semantic_query": "q",
            "visual_query": "v",
            "selected_candidate_id": footage_id,
            "missing": False,
            "candidates": candidates,
        }
        for index in range(4)
    ]

    # Without a brand kit the captions come from blueprint on-screen text.
    plain = recreation_service.build_timeline(blueprint, segments)
    assert len(plain["captions"]["segments"]) == 1
    seed = plain["captions"]["segments"][0]
    assert seed["text"] == "STOP DOING THIS"
    assert seed["start_seconds"] == pytest.approx(0.1)
    assert seed["end_seconds"] == pytest.approx(1.2)
    assert seed["animation"]["in"] == "pop"
    assert plain["brand"] == {"brand_kit_id": None, "applied": []}

    applied = recreation_service.build_timeline(
        blueprint,
        segments,
        brand_kit_id=kit_id,
        brand_kit={"id": kit_id, "settings": settings},
        brand_assets=assets,
    )
    assert applied["brand"]["brand_kit_id"] == kit_id
    assert applied["brand"]["applied"] == [
        "canvas",
        "captions_style",
        "transition",
        "logo",
        "watermark",
        "intro",
        "outro",
    ]
    assert applied["canvas"]["width"] == 1080 and applied["canvas"]["height"] == 1920
    assert applied["canvas"]["background"] == "#050505"
    style = applied["captions"]["style"]
    assert style["preset"] == "bold_block"
    assert style["font_size"] == 60
    assert style["highlight_color"] == "#00FF66"
    assert applied["captions"]["segments"][0]["position"] == {
        "x": 0.5,
        "y": 0.75,
        "anchor": "center",
    }
    assert all(
        clip["transition_out"] == {"type": "fade", "duration_seconds": 0.2}
        for clip in applied["clips"]
    )
    assert [overlay["id"] for overlay in applied["overlays"]] == [
        "brand_logo",
        "brand_watermark",
    ]
    assert applied["overlays"][0]["storage_key"] == "brand/logo.png"
    assert applied["overlays"][1]["opacity"] == 0.85
    assert applied["metadata"]["brand_intro"]["storage_key"] == "brand/intro.mp4"
    assert applied["metadata"]["brand_outro"]["storage_key"] == "brand/outro.mp4"

    # Switching the format changes the canvas but not clip durations.
    landscape = dict(settings)
    landscape["default_format"] = {"aspect_ratio": "16:9", "fps": 30, "background": "#050505"}
    converted = brand_service.apply_brand_to_timeline(
        plain, {"id": kit_id, "settings": landscape}, assets
    )
    assert converted["canvas"]["width"] == 1920 and converted["canvas"]["height"] == 1080
    assert converted["duration_seconds"] == pytest.approx(8.0)

    stripped = brand_service.strip_brand_from_timeline(applied)
    assert stripped["brand"] == {"brand_kit_id": None, "applied": []}
    assert stripped["overlays"] == []
    assert "brand_intro" not in stripped["metadata"]
    assert "brand_outro" not in stripped["metadata"]

    # Studio edits: trims shift later clips and clamp captions to the new end.
    trimmed = studio_service.apply_timeline_edits(
        plain,
        {
            "clip_edits": [
                {"clip_id": "clip_1", "source_end_seconds": 1.2, "volume": 0.0},
                {"clip_id": "clip_2", "source_start_seconds": 0.5},
                {
                    "clip_id": "clip_4",
                    "transition_out": {"type": "fade", "duration_seconds": 0.4},
                },
            ]
        },
        {footage_id: 4.0},
    )
    clips = trimmed["clips"]
    assert [round(c["timeline_start_seconds"], 2) for c in clips] == [0.0, 1.2, 2.7, 4.7]
    assert [round(c["timeline_end_seconds"], 2) for c in clips] == [1.2, 2.7, 4.7, 6.7]
    assert trimmed["duration_seconds"] == pytest.approx(6.7)
    assert clips[0]["volume"] == 0.0
    assert clips[1]["source"]["source_start_seconds"] == 0.5
    assert clips[1]["zoom"][-1]["at_seconds"] == pytest.approx(1.5)
    assert clips[3]["transition_out"] == {"type": "fade", "duration_seconds": 0.4}
    assert len(trimmed["captions"]["segments"]) == 1
    assert trimmed["captions"]["segments"][0]["text"] == "STOP DOING THIS"

    recaptioned = studio_service.apply_timeline_edits(
        trimmed,
        {
            "captions": [
                {"start_seconds": 0.2, "end_seconds": 1.2, "text": "FIRST CAPTION"},
                {"start_seconds": 4.0, "end_seconds": 9.0, "text": "CLAMPED CAPTION"},
            ],
            "caption_style": {
                "preset": "word_highlight",
                "font_size": 72,
                "highlight_color": "#FF0055",
                "uppercase": False,
            },
        },
    )
    assert len(recaptioned["captions"]["segments"]) == 2
    assert recaptioned["captions"]["segments"][1]["end_seconds"] == pytest.approx(6.7)
    recaptioned_style = recaptioned["captions"]["style"]
    assert recaptioned_style["preset"] == "word_highlight"
    assert recaptioned_style["font_size"] == 72
    assert recaptioned_style["highlight_color"] == "#FF0055"
    assert recaptioned_style["color"] == "#FFFFFF"
    assert recaptioned_style["stroke_width"] == 4
    assert recaptioned_style["uppercase"] is False

    with pytest.raises(studio_service.StudioError, match="only 4.00 s long"):
        studio_service.apply_timeline_edits(
            plain, {"clip_edits": [{"clip_id": "clip_1", "source_end_seconds": 5.0}]}, {footage_id: 4.0}
        )
    with pytest.raises(studio_service.StudioError, match="Unknown clip"):
        studio_service.apply_timeline_edits(
            plain, {"clip_edits": [{"clip_id": "clip_99", "volume": 0.5}]}
        )
    with pytest.raises(studio_service.StudioError, match="after the end"):
        studio_service.apply_timeline_edits(
            plain, {"captions": [{"start_seconds": 20.0, "end_seconds": 21.0, "text": "LATE"}]}
        )

    # ASS subtitle output carries the style, wrapping and position.
    ass = media.build_ass_subtitles(
        [
            {
                "start_seconds": 0.1,
                "end_seconds": 1.2,
                "text": "stop doing this today",
                "position": {"x": 0.5, "y": 0.75, "anchor": "center"},
            }
        ],
        style,
        width=1080,
        height=1920,
    )
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass
    assert "DejaVu Sans,60" in ass
    assert "STOP DOING THIS\\NTODAY" in ass
    assert "\\an5\\pos(540.0,1440.0)" in ass


@pytest.mark.skipif(not ffmpeg_available(), reason="FFmpeg is needed for brand render tests")
def test_brand_kit_api_and_branded_render(
    create_auth_user, test_database_url, tmp_path
) -> None:
    app = create_app(
        make_settings(
            database_url=test_database_url,
            api_public_url="http://localhost:8000",
            frontend_url="http://localhost:3000",
        )
    )
    worker_settings = make_settings(
        database_url=test_database_url,
        ffmpeg_binary=TEST_FFMPEG,
        ffprobe_binary=TEST_FFPROBE,
        job_backoff_seconds=0.0,
        worker_poll_interval=0.05,
        gemini_api_key=None,
    )
    storage = InMemoryStorage()
    with TestClient(app) as client:
        app.state.storage = storage
        user_id, token = create_auth_user()
        headers = auth_headers(token)
        other_user_id, other_token = create_auth_user()
        other_headers = auth_headers(other_token)
        project_id = client.post(
            "/api/v1/projects", json={"name": "Brand flow"}, headers=headers
        ).json()["id"]
        blueprint_json = _blueprint()
        reference_id, blueprint_id = _insert_blueprint_fixture(
            test_database_url, user_id, project_id, blueprint_json
        )
        # Keep the reference row linked to a real object for cleanup paths.
        assert reference_id and blueprint_id

        # 1. Create kits. The first kit becomes the default automatically.
        created = client.post(
            "/api/v1/brand-kits",
            json={"name": "Studio Brand", **_kit_settings()},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        kit = created.json()
        kit_id = kit["id"]
        assert kit["is_default"] is True
        assert kit["caption_style"]["preset"] == "bold_block"
        assert kit["caption_style"]["font_size"] == 60
        assert kit["default_format"]["aspect_ratio"] == "9:16"
        assert kit["editing_style"] == {"default_transition": "fade", "transition_duration": 0.2}
        assert kit["assets"] == []

        listing = client.get("/api/v1/brand-kits", headers=headers)
        assert listing.status_code == 200
        assert listing.json()["total"] == 1
        assert client.get(f"/api/v1/brand-kits/{kit_id}", headers=other_headers).status_code == 404
        assert client.patch(
            f"/api/v1/brand-kits/{kit_id}", json={"name": "Hijack"}, headers=other_headers
        ).status_code == 404

        second = client.post(
            "/api/v1/brand-kits",
            json={"name": "Second Brand", "is_default": True},
            headers=headers,
        )
        assert second.status_code == 201, second.text
        second_id = second.json()["id"]
        assert second.json()["is_default"] is True
        first_after = client.get(f"/api/v1/brand-kits/{kit_id}", headers=headers).json()
        assert first_after["is_default"] is False
        promoted = client.patch(
            f"/api/v1/brand-kits/{kit_id}", json={"is_default": True}, headers=headers
        )
        assert promoted.status_code == 200
        assert promoted.json()["is_default"] is True
        assert (
            client.get(f"/api/v1/brand-kits/{second_id}", headers=headers).json()["is_default"]
            is False
        )
        assert (
            client.patch(
                "/api/v1/brand-kits/00000000-0000-4000-8000-000000000000",
                json={"name": "Nope"},
                headers=headers,
            ).status_code
            == 404
        )

        # 2. Upload assets through signed URLs.
        def upload_asset(kind: str, filename: str, data: bytes, mime: str) -> dict:
            target = client.post(
                f"/api/v1/brand-kits/{kit_id}/assets",
                json={"kind": kind, "filename": filename, "size_bytes": len(data), "mime_type": mime},
                headers=headers,
            )
            assert target.status_code == 201, target.text
            body = target.json()
            storage.objects[body["upload"]["storage_key"]] = data
            complete = client.post(
                f"/api/v1/brand-kits/{kit_id}/assets/{body['asset']['id']}/complete",
                headers=headers,
            )
            assert complete.status_code == 200, complete.text
            return complete.json()

        bad_ext = client.post(
            f"/api/v1/brand-kits/{kit_id}/assets",
            json={"kind": "logo", "filename": "logo.mp4", "size_bytes": 100, "mime_type": "image/png"},
            headers=headers,
        )
        assert bad_ext.status_code == 422
        too_big = client.post(
            f"/api/v1/brand-kits/{kit_id}/assets",
            json={
                "kind": "logo",
                "filename": "logo.png",
                "size_bytes": 50 * 1024 * 1024,
                "mime_type": "image/png",
            },
            headers=headers,
        )
        assert too_big.status_code == 413
        missing = client.post(
            f"/api/v1/brand-kits/{kit_id}/assets",
            json={"kind": "logo", "filename": "logo.png", "size_bytes": 100, "mime_type": "image/png"},
            headers=headers,
        )
        assert missing.status_code == 201
        still_missing = client.post(
            f"/api/v1/brand-kits/{kit_id}/assets/{missing.json()['asset']['id']}/complete",
            headers=headers,
        )
        assert still_missing.status_code == 409
        assert still_missing.json()["error"]["code"] == "upload_missing"

        logo = upload_asset("logo", "logo.png", _png_bytes(), "image/png")
        watermark = upload_asset(
            "watermark", "watermark.png", _png_bytes(color=(34, 211, 238, 255)), "image/png"
        )
        intro_path = make_video(tmp_path / "intro.mp4", duration=1.0, width=360, height=640, fps=24)
        outro_path = make_video(tmp_path / "outro.mp4", duration=1.0, width=360, height=640, fps=24)
        intro = upload_asset("intro", "intro.mp4", intro_path.read_bytes(), "video/mp4")
        outro = upload_asset("outro", "outro.mp4", outro_path.read_bytes(), "video/mp4")
        assert logo["kind"] == "logo" and logo["mime_type"] == "image/png"
        assert logo["size_bytes"] > 0 and logo["storage_key"] in storage.objects
        assets_list = client.get(f"/api/v1/brand-kits/{kit_id}/assets", headers=headers)
        assert assets_list.status_code == 200
        assert {item["kind"] for item in assets_list.json()["items"]} == {
            "logo",
            "watermark",
            "intro",
            "outro",
        }
        file_redirect = client.get(
            f"/api/v1/brand-assets/{logo['id']}/file", headers=headers, follow_redirects=False
        )
        assert file_redirect.status_code == 307
        assert file_redirect.headers["location"].startswith("https://storage.test/download/")
        assert (
            client.get(
                f"/api/v1/brand-assets/{logo['id']}/file",
                headers=other_headers,
                follow_redirects=False,
            ).status_code
            == 404
        )

        # 3. Configure the kit with the uploaded assets.
        def logo_slot(asset_id: str) -> dict:
            return {
                "enabled": True,
                "asset_id": asset_id,
                "position": {"x": 0.08, "y": 0.07, "anchor": "top_left"},
                "width": 0.18,
                "opacity": 1.0,
            }

        def watermark_slot(asset_id: str) -> dict:
            return {
                "enabled": True,
                "asset_id": asset_id,
                "position": {"x": 0.92, "y": 0.06, "anchor": "top_right"},
                "width": 0.16,
                "opacity": 0.85,
            }

        wrong_kind = client.patch(
            f"/api/v1/brand-kits/{kit_id}",
            json={"logo": logo_slot(watermark["id"])},
            headers=headers,
        )
        assert wrong_kind.status_code == 422
        assert wrong_kind.json()["error"]["code"] == "invalid_asset"
        patched = client.patch(
            f"/api/v1/brand-kits/{kit_id}",
            json={
                "logo": logo_slot(logo["id"]),
                "watermark": watermark_slot(watermark["id"]),
                "intro_outro": {
                    "intro_asset_id": intro["id"],
                    "outro_asset_id": outro["id"],
                    "use_intro": True,
                    "use_outro": True,
                },
                "text_position": {"x": 0.5, "y": 0.74, "anchor": "center"},
            },
            headers=headers,
        )
        assert patched.status_code == 200, patched.text
        kit = patched.json()
        assert kit["logo"]["asset_id"] == logo["id"]
        assert kit["watermark"]["asset_id"] == watermark["id"]
        assert kit["intro_outro"]["intro_asset_id"] == intro["id"]

        # 4. Footage asset and a raw timeline, then apply the brand through the API.
        footage_key = "projects/brand/own_clip.mp4"
        clip_path = make_video(tmp_path / "own_clip.mp4", duration=4.0, width=540, height=960, fps=24)
        clip_bytes = clip_path.read_bytes()
        storage.objects[footage_key] = clip_bytes
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            footage_row = conn.execute(
                """
                insert into public.footage_assets
                  (user_id, project_id, source_type, filename, title, mime_type, size_bytes,
                   storage_location, original_storage_key, duration_seconds, width, height, fps,
                   orientation, status, metadata)
                values (%s, %s, 'upload', 'own_clip.mp4', 'Own clip', 'video/mp4', %s, 'supabase',
                        %s, 4.0, 540, 960, 24.0, 'portrait', 'ready', %s)
                returning id
                """,
                (user_id, project_id, len(clip_bytes), footage_key, Jsonb({"has_audio": True})),
            ).fetchone()
            assert footage_row is not None
            footage_id = str(footage_row[0])

        content_created = client.post(
            "/api/v1/content",
            json={"project_id": project_id, "reference_video_id": reference_id},
            headers=headers,
        )
        assert content_created.status_code == 201, content_created.text
        content = content_created.json()
        content_id = content["id"]
        # The first kit is the default, so the new content item uses it automatically.
        assert content["brand_kit_id"] == kit_id

        segments = [
            {
                "segment_index": index,
                "role": "hook",
                "duration_seconds": 2.0,
                "semantic_query": "q",
                "visual_query": "v",
                "selected_candidate_id": footage_id,
                "missing": False,
                "candidates": [
                    {
                        "candidate_id": footage_id,
                        "footage_id": footage_id,
                        "scene_id": None,
                        "source_start_seconds": 0.0,
                        "source_end_seconds": 2.0,
                        "score": 0.9,
                    }
                ],
            }
            for index in range(4)
        ]
        raw_timeline = recreation_service.build_timeline(
            blueprint_json,
            segments,
            content_item_id=content_id,
            blueprint_id=blueprint_id,
            reference_video_id=reference_id,
            brand_kit_id=kit_id,
        )
        with psycopg.connect(test_database_url, autocommit=True) as conn:
            conn.execute(
                "update public.content_items set timeline = %s, status = 'ready_to_render' "
                "where id = %s",
                (Jsonb(raw_timeline), content_id),
            )
        apply_brand = client.patch(
            f"/api/v1/content/{content_id}",
            json={"brand_kit_id": kit_id},
            headers=headers,
        )
        assert apply_brand.status_code == 200, apply_brand.text
        branded = apply_brand.json()
        timeline = branded["timeline"]
        assert timeline["brand"]["brand_kit_id"] == kit_id
        assert timeline["brand"]["applied"] == [
            "canvas",
            "captions_style",
            "transition",
            "logo",
            "watermark",
            "intro",
            "outro",
        ]
        assert timeline["canvas"]["width"] == 1080 and timeline["canvas"]["height"] == 1920
        assert timeline["captions"]["style"]["font_size"] == 60
        assert [overlay["id"] for overlay in timeline["overlays"]] == [
            "brand_logo",
            "brand_watermark",
        ]
        assert all(
            clip["transition_out"] == {"type": "fade", "duration_seconds": 0.2}
            for clip in timeline["clips"]
        )
        assert timeline["metadata"]["brand_intro"]["storage_key"] == intro["storage_key"]
        assert timeline["metadata"]["brand_outro"]["storage_key"] == outro["storage_key"]

        cleared = client.patch(
            f"/api/v1/content/{content_id}",
            json={"brand_kit_id": None},
            headers=headers,
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["brand_kit_id"] is None
        assert cleared.json()["timeline"]["brand"] == {"brand_kit_id": None, "applied": []}
        assert cleared.json()["timeline"]["overlays"] == []
        reapplied = client.patch(
            f"/api/v1/content/{content_id}",
            json={"brand_kit_id": kit_id},
            headers=headers,
        )
        assert reapplied.status_code == 200
        assert "brand_logo" in [o["id"] for o in reapplied.json()["timeline"]["overlays"]]
        missing_kit = client.patch(
            f"/api/v1/content/{content_id}",
            json={"brand_kit_id": "00000000-0000-4000-8000-000000000000"},
            headers=headers,
        )
        assert missing_kit.status_code == 404
        assert missing_kit.json()["error"]["code"] == "brand_kit_not_found"

        # 5. Studio edits through the API.
        combined = client.patch(
            f"/api/v1/content/{content_id}",
            json={
                "brand_kit_id": kit_id,
                "timeline_edits": {"clip_edits": [{"clip_id": "clip_1", "volume": 0.5}]},
            },
            headers=headers,
        )
        assert combined.status_code == 422
        edited = client.patch(
            f"/api/v1/content/{content_id}",
            json={
                "timeline_edits": {
                    "clip_edits": [
                        {"clip_id": "clip_1", "source_end_seconds": 1.4, "volume": 0.0},
                        {
                            "clip_id": "clip_2",
                            "source_start_seconds": 0.5,
                            "transition_out": {"type": "cut", "duration_seconds": 0.0},
                        },
                        {"clip_id": "clip_4", "transition_out": {"type": "fade", "duration_seconds": 0.4}},
                    ],
                    "captions": [
                        {"start_seconds": 0.2, "end_seconds": 1.3, "text": "BRAND CAPTION"},
                        {"start_seconds": 3.0, "end_seconds": 10.0, "text": "ENDS WITH THE VIDEO"},
                    ],
                    "caption_style": {
                        "preset": "word_highlight",
                        "font_size": 72,
                        "highlight_color": "#00FF66",
                        "uppercase": False,
                    },
                }
            },
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        edited_body = edited.json()
        assert edited_body["status"] == "ready_to_render"
        edited_timeline = edited_body["timeline"]
        assert edited_timeline["duration_seconds"] == pytest.approx(6.9)
        assert [round(c["timeline_start_seconds"], 2) for c in edited_timeline["clips"]] == [
            0.0,
            1.4,
            2.9,
            4.9,
        ]
        assert edited_timeline["clips"][0]["volume"] == 0.0
        assert edited_timeline["clips"][3]["transition_out"] == {
            "type": "fade",
            "duration_seconds": 0.4,
        }
        assert [seg["text"] for seg in edited_timeline["captions"]["segments"]] == [
            "BRAND CAPTION",
            "ENDS WITH THE VIDEO",
        ]
        assert edited_timeline["captions"]["segments"][1]["end_seconds"] == pytest.approx(6.9)
        assert edited_timeline["captions"]["style"]["preset"] == "word_highlight"
        assert edited_timeline["captions"]["style"]["font_size"] == 72
        assert edited_timeline["captions"]["style"]["highlight_color"] == "#00FF66"
        assert edited_timeline["captions"]["style"]["uppercase"] is False
        # Brand overlays survive a caption edit.
        assert [o["id"] for o in edited_timeline["overlays"]] == [
            "brand_logo",
            "brand_watermark",
        ]

        too_long_trim = client.patch(
            f"/api/v1/content/{content_id}",
            json={
                "timeline_edits": {
                    "clip_edits": [{"clip_id": "clip_1", "source_end_seconds": 5.0}]
                }
            },
            headers=headers,
        )
        assert too_long_trim.status_code == 422
        assert too_long_trim.json()["error"]["code"] == "timeline_edit_invalid"
        bad_caption = client.patch(
            f"/api/v1/content/{content_id}",
            json={
                "timeline_edits": {
                    "captions": [{"start_seconds": 50.0, "end_seconds": 51.0, "text": "LATE"}]
                }
            },
            headers=headers,
        )
        assert bad_caption.status_code == 422
        wrong_user = client.patch(
            f"/api/v1/content/{content_id}",
            json={"timeline_edits": {"clip_edits": [{"clip_id": "clip_1", "volume": 0.5}]}},
            headers=other_headers,
        )
        assert wrong_user.status_code == 404

        # 6. Render a preview with captions, logo/watermark, fade and intro/outro.
        queued = client.post(
            f"/api/v1/content/{content_id}/render",
            json={"preview": True},
            headers=headers,
        )
        assert queued.status_code == 202, queued.text
        render_id = queued.json()["render"]["id"]
        processed = asyncio.run(run_queue(worker_settings, storage))
        assert processed >= 1
        content_after = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert content_after["status"] == "review", content_after.get("error")
        renders = client.get(
            f"/api/v1/content/{content_id}/renders", headers=headers
        ).json()
        assert renders["total"] == 1
        render = renders["items"][0]
        assert render["id"] == render_id
        assert render["status"] == "ready", render.get("error")
        assert render["error"] is None
        assert render["job"]["status"] == "succeeded"
        job = client.get(f"/api/v1/jobs/{render['job']['id']}", headers=headers).json()
        result = job["result"]
        assert result["captions"] == 2
        assert result["overlays"] == 2
        assert result["intro_seconds"] == pytest.approx(1.0, abs=0.05)
        assert result["outro_seconds"] == pytest.approx(1.0, abs=0.05)
        assert result["clips"] == 4
        expected_total = 1.0 + 6.9 + 1.0
        assert render["duration_seconds"] == pytest.approx(expected_total, abs=0.4)
        output_check = tmp_path / "branded_preview.mp4"
        output_check.write_bytes(storage.objects[render["output_storage_key"]])
        probe = media.probe_video(output_check, ffprobe_binary=TEST_FFPROBE)
        assert probe["width"] == 540 and probe["height"] == 960
        assert probe["has_audio"] is True
        assert probe["duration_seconds"] == pytest.approx(expected_total, abs=0.4)

        # 7. Deleting an asset clears kit references; deleting a kit removes stored files.
        delete_logo = client.delete(
            f"/api/v1/brand-kits/{kit_id}/assets/{logo['id']}", headers=headers
        )
        assert delete_logo.status_code == 204
        after_delete = client.get(f"/api/v1/brand-kits/{kit_id}", headers=headers).json()
        assert after_delete["logo"]["asset_id"] is None
        assert after_delete["logo"]["enabled"] is False
        assert all(asset["id"] != logo["id"] for asset in after_delete["assets"])
        assert logo["storage_key"] not in storage.objects
        # Apply the updated kit so the timeline no longer points at the deleted logo.
        reapply = client.patch(
            f"/api/v1/content/{content_id}",
            json={"brand_kit_id": kit_id},
            headers=headers,
        )
        assert reapply.status_code == 200
        assert [o["id"] for o in reapply.json()["timeline"]["overlays"]] == [
            "brand_watermark"
        ]

        delete_kit = client.delete(f"/api/v1/brand-kits/{kit_id}", headers=headers)
        assert delete_kit.status_code == 204
        assert client.get(f"/api/v1/brand-kits/{kit_id}", headers=headers).status_code == 404
        for asset in (watermark, intro, outro):
            assert asset["storage_key"] not in storage.objects
        after_kit_delete = client.get(f"/api/v1/content/{content_id}", headers=headers).json()
        assert after_kit_delete["brand_kit_id"] is None
        assert client.delete(f"/api/v1/brand-kits/{second_id}", headers=headers).status_code == 204
        client.delete(f"/api/v1/content/{content_id}", headers=headers)
        client.delete(f"/api/v1/projects/{project_id}", headers=headers)

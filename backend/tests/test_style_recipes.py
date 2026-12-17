from __future__ import annotations

import json
from copy import deepcopy

import psycopg
from psycopg.types.json import Jsonb

from app.services import style_recipes
from tests.conftest import auth_headers


def _blueprint(
    *,
    aspect: str = "9:16",
    cpm: float = 30.0,
    median_cut: float = 2.0,
    opening_cut: float = 1.5,
    voice: bool = True,
    captions: bool = True,
    caption_style: dict | None = None,
    text_blocks: int = 1,
    text_color: str = "#FFFFFF",
    animate_text: bool = False,
    music_bpm: float | None = None,
    music_style: str | None = None,
    background: bool = False,
    sfx: int = 0,
    zoom: tuple[float, float] = (1.0, 1.05),
    duration: float = 20.0,
) -> dict:
    segments = []
    segment_duration = duration / 2
    for index in range(2):
        start = index * segment_duration
        texts = []
        for text_index in range(text_blocks):
            texts.append(
                {
                    "text": f"word {index}-{text_index}",
                    "role": "hook" if index == 0 else "proof",
                    "position": {"x": 0.5, "y": 0.75},
                    "font": {
                        "family_class": "bold_sans",
                        "uppercase": True,
                        "size_ratio": 0.07,
                    },
                    "animation": "pop" if animate_text else "none",
                    "color": text_color,
                    "highlight_color": text_color if text_index == 0 else None,
                    "start_seconds": start,
                    "end_seconds": start + segment_duration,
                }
            )
        segments.append(
            {
                "index": index,
                "start_seconds": start,
                "end_seconds": start + segment_duration,
                "duration_seconds": segment_duration,
                "shot_type": "talking_head" if voice else "b_roll",
                "framing": {
                    "subject": "person",
                    "screen_position": "center",
                    "headroom": None,
                    "face_coverage": None,
                },
                "camera_motion": {"type": "static", "intensity": 0.0},
                "zoom": {"start_scale": zoom[0], "end_scale": zoom[1]},
                "transition_in": {"type": "cut", "duration_seconds": 0.0},
                "transition_out": {"type": "cut", "duration_seconds": 0.0},
                "on_screen_text": texts,
                "audio": {
                    "speech": voice,
                    "music": background,
                    "beat_markers": [],
                    "sfx": [],
                },
                "content": {
                    "transcript": "hello world" if voice else "",
                    "role": "hook" if index == 0 else "proof",
                },
                "replacement_requirement": {
                    "semantic_query": "query",
                    "visual_query": "visual",
                    "must_include": [],
                    "avoid": [],
                    "orientation": "any",
                    "min_source_seconds": 1.0,
                    "energy": "medium",
                },
                "measured": {},
            }
        )
    return {
        "schema_version": "1.0",
        "duration_seconds": duration,
        "canvas": {
            "width": 1920 if aspect == "16:9" else 1080,
            "height": 1080 if aspect == "16:9" else 1920,
            "fps": 30.0,
            "aspect_ratio": aspect,
        },
        "summary": {
            "topic": "Test reference",
            "hook": "A hook",
            "conclusion": "",
            "structure": ["hook", "proof"],
        },
        "pacing": {
            "cuts_per_minute": cpm,
            "median_cut_seconds": median_cut,
            "opening_cut_seconds": opening_cut,
        },
        "segments": segments,
        "captions": {
            "present": captions,
            "style": caption_style or {},
            "summary": "Burned-in captions" if captions else "",
        },
        "audio_summary": {
            "has_voiceover": voice,
            "music_bpm": music_bpm,
            "music_style": music_style,
            "sfx_count": sfx,
            "background_audio_present": background,
            "background_db": -18.0 if background else None,
        },
        "metadata": {},
    }


def test_fast_music_reference_picks_gym_edits() -> None:
    blueprint = _blueprint(
        aspect="16:9",
        cpm=180.0,
        median_cut=0.33,
        opening_cut=0.4,
        voice=False,
        captions=False,
        music_bpm=160.0,
        music_style="phonk",
        background=True,
        sfx=6,
    )
    recipe = style_recipes.build_style_recipe(blueprint)
    assert recipe["style_id"] == "gym-edits"
    assert recipe["family"] == "tof"
    assert recipe["engine"] == "python"
    assert 0.25 <= recipe["confidence"] <= 0.95
    assert any("music" in reason.lower() for reason in recipe["reasons"])
    assert recipe["params"]["music"]["bpm"] == 160.0
    assert recipe["params"]["music"]["present"] is True
    assert recipe["params"]["cut_every_seconds"] == 0.33
    assert recipe["params"]["aspect_ratio"] == "16:9"
    assert len(recipe["alternates"]) == 3
    json.dumps(recipe)


def test_cinematic_music_reference_picks_vlog_edits() -> None:
    blueprint = _blueprint(
        aspect="16:9",
        cpm=18.0,
        median_cut=3.2,
        opening_cut=2.4,
        voice=False,
        captions=False,
        text_blocks=2,
        text_color="#D4A64A",
        music_bpm=100.0,
        music_style="cinematic ambient",
        background=True,
        zoom=(1.0, 1.12),
    )
    recipe = style_recipes.build_style_recipe(blueprint)
    assert recipe["style_id"] == "vlog-edits"
    assert recipe["family"] == "tof"
    assert any("music" in reason.lower() for reason in recipe["reasons"])


def test_fast_red_text_talking_reference_picks_papercut() -> None:
    blueprint = _blueprint(
        cpm=75.0,
        median_cut=0.8,
        opening_cut=0.6,
        captions=False,
        text_blocks=4,
        text_color="#D22836",
        animate_text=True,
        sfx=8,
        music_bpm=140.0,
        background=True,
        zoom=(1.0, 1.1),
    )
    recipe = style_recipes.build_style_recipe(blueprint)
    assert recipe["style_id"] == "papercut"
    assert recipe["family"] == "talking_head"
    assert any("fast cuts" in reason.lower() for reason in recipe["reasons"])
    assert recipe["params"]["zoom_punch"] == 0.1


def test_violet_italic_caption_reference_picks_amethyst() -> None:
    blueprint = _blueprint(
        cpm=22.0,
        median_cut=2.7,
        opening_cut=1.6,
        caption_style={
            "preset": "italic_display",
            "uppercase": True,
            "highlight_color": "#8A2FD6",
        },
        text_blocks=1,
        text_color="#6A0FB4",
        background=True,
        music_bpm=105.0,
    )
    recipe = style_recipes.build_style_recipe(blueprint)
    assert recipe["style_id"] == "amethyst"
    assert any("violet" in reason.lower() for reason in recipe["reasons"])


def test_green_glitch_reference_picks_cortex() -> None:
    blueprint = _blueprint(
        cpm=30.0,
        median_cut=2.0,
        opening_cut=1.5,
        caption_style={"preset": "bold_sans", "uppercase": True},
        text_blocks=3,
        text_color="#4CFF9A",
        animate_text=True,
        sfx=4,
    )
    recipe = style_recipes.build_style_recipe(blueprint)
    assert recipe["style_id"] == "cortex"
    assert any("green" in reason.lower() or "neon" in reason.lower() for reason in recipe["reasons"])


def test_recipe_is_deterministic_and_handles_empty_signals() -> None:
    blueprint = _blueprint(cpm=0.0, median_cut=0.0, opening_cut=0.0, captions=False, text_blocks=0, voice=False)
    first = style_recipes.build_style_recipe(blueprint)
    second = style_recipes.build_style_recipe(deepcopy(blueprint))
    assert first == second
    assert first["style_id"] == "hyperframes"
    assert first["confidence"] == 0.2
    assert first["reasons"]


def _insert_blueprint(database_url: str, user_id: object, project_id: str, payload: dict) -> str:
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
        reference_id = reference_row[0]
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
        return str(blueprint_row[0])


def test_style_recipe_api(client, create_auth_user, test_database_url) -> None:
    user_id, token = create_auth_user()
    headers = auth_headers(token)
    project_id = client.post(
        "/api/v1/projects", json={"name": "Recipes"}, headers=headers
    ).json()["id"]
    blueprint_id = _insert_blueprint(
        test_database_url,
        user_id,
        project_id,
        _blueprint(
            aspect="16:9",
            cpm=180.0,
            median_cut=0.33,
            opening_cut=0.4,
            voice=False,
            captions=False,
            music_bpm=160.0,
            music_style="phonk",
            background=True,
            sfx=6,
        ),
    )

    response = client.get(
        f"/api/v1/edit-blueprints/{blueprint_id}/style-recipe", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["blueprint_id"] == blueprint_id
    assert body["style_id"] == "gym-edits"
    assert body["style_name"] == "Gym Edits"
    assert body["params"]["music"]["bpm"] == 160.0
    assert body["reasons"]

    missing = client.get(
        "/api/v1/edit-blueprints/00000000-0000-0000-0000-000000000000/style-recipe",
        headers=headers,
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"

    assert (
        client.get(
            f"/api/v1/edit-blueprints/{blueprint_id}/style-recipe"
        ).status_code
        == 401
    )

    _, other_token = create_auth_user()
    hidden = client.get(
        f"/api/v1/edit-blueprints/{blueprint_id}/style-recipe",
        headers=auth_headers(other_token),
    )
    assert hidden.status_code == 404

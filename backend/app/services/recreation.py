"""Pure recreation logic: scoring, clip in/out points and timeline assembly.

Matching scores and timeline timings are deterministic code. No LLM is used
here. All weights live in MATCH_WEIGHTS so they can be tuned in one place.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import sqrt
from typing import Any

from pydantic import ValidationError

from app.schemas.recreation import TimelineDocument
from app.services import brand as brand_service

MATCH_WEIGHTS: dict[str, float] = {
    "text": 0.55,
    "visual": 0.35,
    "duration": 0.07,
    "unused": 0.03,
}

# Small tolerance for scene durations measured in seconds.
DURATION_EPSILON = 0.06

STANDARD_TRACKS = [
    {"id": "video_main", "type": "video"},
    {"id": "captions", "type": "captions"},
    {"id": "overlays", "type": "overlay"},
    {"id": "audio_voice", "type": "audio"},
    {"id": "audio_music", "type": "audio"},
    {"id": "audio_sfx", "type": "audio"},
]


class TimelineError(Exception):
    """Raised when a timeline cannot be built or fails validation."""


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def aspect_ratio(width: int, height: int) -> str:
    from app.services.references import aspect_ratio as _aspect_ratio

    return _aspect_ratio(width, height)


def output_canvas(blueprint_canvas: dict[str, Any]) -> dict[str, Any]:
    """Standard short-form output format based on the reference aspect ratio."""
    width = int(blueprint_canvas.get("width") or 1080)
    height = int(blueprint_canvas.get("height") or 1920)
    if height > width:
        out_w, out_h = 1080, 1920
    elif width > height:
        out_w, out_h = 1920, 1080
    else:
        out_w, out_h = 1080, 1080
    return {
        "width": out_w,
        "height": out_h,
        "fps": 30.0,
        "aspect_ratio": aspect_ratio(out_w, out_h),
        "background": "#0A0A0A",
    }


def preview_dimensions(canvas: dict[str, Any], max_edge: int = 540) -> tuple[int, int]:
    """Even dimensions for a lower-resolution preview render.

    `max_edge` caps the shorter side. A 1080x1920 canvas becomes 540x960.
    """
    width = int(canvas.get("width") or 1080)
    height = int(canvas.get("height") or 1920)
    shorter = max(1, min(width, height))
    scale = min(1.0, max_edge / float(shorter))
    out_w = max(2, int(round(width * scale / 2.0)) * 2)
    out_h = max(2, int(round(height * scale / 2.0)) * 2)
    return out_w, out_h


def normalize_vector(values: list[float]) -> list[float]:
    norm = sqrt(sum(float(value) * float(value) for value in values))
    if norm <= 0:
        return [0.0 for _ in values]
    return [float(value) / norm for value in values]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    a = normalize_vector(left)
    b = normalize_vector(right)
    dot = sum(x * y for x, y in zip(a, b))
    return max(-1.0, min(1.0, dot))


def clamp_similarity(value: float) -> float:
    """Map a cosine similarity into 0..1 (negative similarity counts as no match)."""
    return max(0.0, min(1.0, float(value)))


def duration_fit(asset_duration: float | None, needed: float) -> float:
    if not asset_duration or asset_duration <= 0 or needed <= 0:
        return 0.0
    return max(0.0, min(1.0, needed / max(float(asset_duration), float(needed))))


def select_in_out(
    scene_start: float, scene_end: float, asset_duration: float, needed: float
) -> tuple[float, float] | None:
    """Pick source in/out points inside one scene for the required duration."""
    if needed <= 0 or asset_duration <= 0:
        return None
    start = max(0.0, float(scene_start))
    end = min(float(asset_duration), float(scene_end))
    if end - start < needed - DURATION_EPSILON:
        return None
    out_end = min(float(asset_duration), start + needed)
    if out_end - start < needed - DURATION_EPSILON:
        return None
    if out_end - start <= 0.02:
        return None
    return round(start, 3), round(out_end, 3)


def score_candidate(
    *,
    text_similarity: float,
    visual_similarity: float,
    has_visual: bool,
    fit: float,
    unused: bool,
    weights: dict[str, float] | None = None,
) -> float:
    """Weighted score in 0..1. Missing visual embeddings renormalize the weights."""
    active = dict(weights or MATCH_WEIGHTS)
    if not has_visual:
        active.pop("visual", None)
    total_weight = sum(active.values()) or 1.0
    score = (
        active.get("text", 0.0) * clamp_similarity(text_similarity)
        + active.get("visual", 0.0) * clamp_similarity(visual_similarity)
        + active.get("duration", 0.0) * max(0.0, min(1.0, fit))
        + active.get("unused", 0.0) * (1.0 if unused else 0.0)
    ) / total_weight
    return round(score, 4)


def candidate_id(footage_id: str, scene_id: str | None) -> str:
    return f"{footage_id}:{scene_id}" if scene_id else str(footage_id)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


CAPTION_ANIMATIONS = {"none", "pop", "fade", "slide"}


def captions_from_blueprint(
    blueprint_segments: list[dict[str, Any]],
    placements: dict[int, tuple[float, float]],
    *,
    highlight_color: str = "#FFD400",
    max_segments: int = 100,
) -> list[dict[str, Any]]:
    """Seed timeline captions from blueprint on-screen text with mapped times.

    `placements` maps a blueprint segment index to (timeline_start, duration) of
    the clip that filled it. Text without a matched clip is skipped.
    """
    captions: list[dict[str, Any]] = []
    for position, segment in enumerate(blueprint_segments):
        index = int(segment.get("index", position))
        placement = placements.get(index)
        if placement is None:
            continue
        offset, clip_duration = placement
        if clip_duration <= 0.02:
            continue
        entries = segment.get("on_screen_text") or []
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            text = str(entry.get("text") or "").strip()[:240]
            if not text:
                continue
            try:
                local_start = float(entry.get("start_seconds", 0.0))
            except (TypeError, ValueError):
                local_start = 0.0
            raw_end = entry.get("end_seconds")
            try:
                local_end = float(raw_end) if raw_end is not None else clip_duration
            except (TypeError, ValueError):
                local_end = clip_duration
            local_start = _clamp(local_start, 0.0, clip_duration)
            local_end = _clamp(local_end, 0.0, clip_duration)
            if local_end - local_start < 0.05:
                continue
            animation = str(entry.get("animation") or "none")
            if animation not in CAPTION_ANIMATIONS:
                animation = "none"
            captions.append(
                {
                    "start_seconds": round(offset + local_start, 3),
                    "end_seconds": round(offset + local_end, 3),
                    "text": text,
                    "words": [],
                    "position": {"x": 0.5, "y": 0.78, "anchor": "center"},
                    "animation": {"in": animation, "out": "none"},
                    "highlight": {"mode": "word", "color": highlight_color},
                }
            )
            if len(captions) >= max_segments:
                return sorted(captions, key=lambda item: item["start_seconds"])
    captions.sort(key=lambda item: item["start_seconds"])
    return captions


def build_timeline(
    blueprint: dict[str, Any],
    segments: list[dict[str, Any]],
    *,
    content_item_id: str | None = None,
    blueprint_id: str | None = None,
    blueprint_version: int | None = None,
    reference_video_id: str | None = None,
    brand_kit_id: str | None = None,
    brand_kit: dict[str, Any] | None = None,
    brand_assets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the standard timeline JSON from blueprint segments and selections.

    `segments` are match segment dicts with `selected_candidate_id` and
    `candidates` (MatchCandidate-like dicts). Segments without a selected
    candidate go into `missing_segments`. Returns `{}` when nothing matched.
    """
    blueprint_segments = blueprint.get("segments") or []
    if not blueprint_segments:
        raise TimelineError("The blueprint has no segments.")
    matches_by_index: dict[int, dict[str, Any]] = {}
    for item in segments:
        try:
            matches_by_index[int(item["segment_index"])] = item
        except (KeyError, TypeError, ValueError):
            continue

    clips: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []
    placements: dict[int, tuple[float, float]] = {}
    cursor = 0.0
    for position, segment in enumerate(blueprint_segments):
        index = int(segment.get("index", position))
        match = matches_by_index.get(index)
        requirement = segment.get("replacement_requirement") or {}
        role = str((segment.get("content") or {}).get("role") or "other")
        selected_id = match.get("selected_candidate_id") if match else None
        candidate: dict[str, Any] | None = None
        if selected_id:
            for option in match.get("candidates") or []:
                if option.get("candidate_id") == selected_id:
                    candidate = option
                    break
        if candidate is None:
            missing.append(
                {
                    "segment_index": index,
                    "role": role,
                    "reason": (match or {}).get("reason") or "no_candidates",
                    "semantic_query": str(requirement.get("semantic_query") or ""),
                    "visual_query": str(requirement.get("visual_query") or ""),
                    "best_score": (match or {}).get("best_score"),
                }
            )
            continue
        source_start = float(candidate["source_start_seconds"])
        source_end = float(candidate["source_end_seconds"])
        clip_duration = round(source_end - source_start, 3)
        if clip_duration <= 0.02:
            missing.append(
                {
                    "segment_index": index,
                    "role": role,
                    "reason": "invalid_candidate",
                    "semantic_query": str(requirement.get("semantic_query") or ""),
                    "visual_query": str(requirement.get("visual_query") or ""),
                    "best_score": candidate.get("score"),
                }
            )
            continue
        zoom_in = segment.get("zoom") or {}
        start_scale = _clamp(float(zoom_in.get("start_scale", 1.0)), 0.5, 2.0)
        end_scale = _clamp(float(zoom_in.get("end_scale", 1.0)), 0.5, 2.0)
        zoom_points = [{"at_seconds": 0.0, "scale": round(start_scale, 3)}]
        if abs(end_scale - start_scale) >= 0.01:
            zoom_points.append({"at_seconds": clip_duration, "scale": round(end_scale, 3)})
        timeline_start = round(cursor, 3)
        timeline_end = round(cursor + clip_duration, 3)
        cursor = timeline_end
        placements[index] = (timeline_start, clip_duration)
        clips.append(
            {
                "id": f"clip_{len(clips) + 1}",
                "track_id": "video_main",
                "source": {
                    "type": "footage",
                    "footage_id": candidate["footage_id"],
                    "scene_id": candidate.get("scene_id"),
                    "storage_location": "supabase",
                    "storage_key": None,
                    "source_start_seconds": round(source_start, 3),
                    "source_end_seconds": round(source_end, 3),
                },
                "timeline_start_seconds": timeline_start,
                "timeline_end_seconds": timeline_end,
                "fit": "cover",
                "transform": {"x": 0.0, "y": 0.0, "scale": 1.0},
                "zoom": zoom_points,
                "speed": 1.0,
                "volume": 1.0,
                "transition_out": {"type": "cut", "duration_seconds": 0.0},
            }
        )
    if not clips:
        return {}
    summary_in = blueprint.get("summary") or {}
    captions_in = blueprint.get("captions") or {}
    caption_style = captions_in.get("style") or {}
    caption_segments = captions_from_blueprint(blueprint_segments, placements)
    document = {
        "schema_version": "1.0",
        "duration_seconds": round(cursor, 3),
        "canvas": output_canvas(blueprint.get("canvas") or {}),
        "tracks": STANDARD_TRACKS,
        "clips": clips,
        "captions": {
            "style": {
                "preset": str(caption_style.get("preset") or "none"),
                "uppercase": bool(caption_style.get("uppercase", True)),
            },
            "segments": caption_segments,
        },
        "overlays": [],
        "audio": {
            "voice_source": "clip_original",
            "music": {
                "storage_key": None,
                "start_seconds": 0.0,
                "volume": 0.0,
                "duck_under_voice": True,
                "fade_in_seconds": 0.0,
                "fade_out_seconds": 0.0,
            },
            "sfx": [],
        },
        "brand": {"brand_kit_id": brand_kit_id, "applied": []},
        "missing_segments": missing,
        "metadata": {
            "created_by": "build_timeline",
            "blueprint_id": blueprint_id,
            "blueprint_version": blueprint_version,
            "reference_video_id": reference_video_id,
            "content_item_id": content_item_id,
            "blueprint_topic": str(summary_in.get("topic") or ""),
            "generated_at": _iso_now(),
        },
    }
    try:
        TimelineDocument.model_validate(document)
    except ValidationError as exc:
        raise TimelineError(str(exc)) from exc
    if brand_kit is not None:
        try:
            return brand_service.apply_brand_to_timeline(
                document, brand_kit, brand_assets or []
            )
        except brand_service.BrandError as exc:
            raise TimelineError(str(exc)) from exc
    return TimelineDocument.model_validate(document).model_dump(mode="json")


def validate_timeline(document: dict[str, Any]) -> TimelineDocument:
    if not document or not document.get("clips"):
        raise TimelineError("The content item has no timeline clips yet.")
    try:
        return TimelineDocument.model_validate(document)
    except ValidationError as exc:
        raise TimelineError(str(exc)) from exc


def refresh_matches(
    matches: dict[str, Any],
    selections: dict[int, str | None],
) -> dict[str, Any]:
    """Apply manual candidate selections to stored match results."""
    updated = {
        key: value for key, value in matches.items() if key != "segments"
    }
    segments_out: list[dict[str, Any]] = []
    matched = 0
    missing = 0
    for raw in matches.get("segments") or []:
        segment = dict(raw)
        index = int(segment.get("segment_index", 0))
        candidates = segment.get("candidates") or []
        if index in selections:
            chosen = selections[index]
            if chosen is not None:
                valid_ids = {option.get("candidate_id") for option in candidates}
                if chosen not in valid_ids:
                    raise TimelineError(
                        f"Candidate {chosen!r} is not available for segment {index}."
                    )
            segment["selected_candidate_id"] = chosen
        selected_id = segment.get("selected_candidate_id")
        if selected_id:
            segment["missing"] = False
            segment["reason"] = None
            matched += 1
        else:
            segment["missing"] = True
            segment["reason"] = "not_selected"
            missing += 1
        segments_out.append(segment)
    updated["segments"] = segments_out
    updated["matched_count"] = matched
    updated["missing_count"] = missing
    return updated

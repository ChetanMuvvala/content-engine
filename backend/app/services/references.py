"""Pure reference-analysis logic: pacing, transcript joins, blueprint assembly.

Measured values (cut times, framing, motion, zoom, audio) come from signal
analysis. Gemini supplies semantic labels only. This module merges both sides
into the versioned blueprint document and validates it.
"""

from __future__ import annotations

from math import gcd
from statistics import median
from typing import Any

from pydantic import ValidationError

from app.schemas.references import BlueprintDocument

VALID_ENERGIES = ("low", "medium", "high")
VALID_ROLES = (
    "hook",
    "context",
    "problem",
    "proof",
    "insight",
    "story",
    "cta",
    "transition",
    "other",
)
VALID_POSITIONS = ("left", "center", "right", "unknown")
VALID_ORIENTATIONS = ("portrait", "landscape", "square")
_SHOT_FROM_SCALE = {
    "close_up": "talking_head_closeup",
    "medium": "talking_head_medium",
    "wide": "talking_head_wide",
}


class BlueprintError(Exception):
    """Raised when a blueprint cannot be built or fails validation."""


def aspect_ratio(width: int, height: int) -> str:
    if width <= 0 or height <= 0:
        return "1:1"
    divisor = gcd(int(width), int(height))
    return f"{int(width) // divisor}:{int(height) // divisor}"


def build_pacing(segments: list[dict[str, Any]]) -> dict[str, float]:
    durations = [
        max(0.0, float(seg["end_seconds"]) - float(seg["start_seconds"])) for seg in segments
    ]
    if not durations:
        return {"cuts_per_minute": 0.0, "median_cut_seconds": 0.0, "opening_cut_seconds": 0.0}
    total = sum(durations)
    cuts = max(0, len(durations) - 1)
    cuts_per_minute = round((cuts / total) * 60.0, 1) if total > 0 else 0.0
    return {
        "cuts_per_minute": cuts_per_minute,
        "median_cut_seconds": round(float(median(durations)), 2),
        "opening_cut_seconds": round(durations[0], 2),
    }


def transcript_for_range(
    transcript: list[dict[str, Any]], start_seconds: float, end_seconds: float
) -> str:
    parts: list[str] = []
    for segment in transcript:
        try:
            seg_start = float(segment.get("start_seconds"))
            seg_end = float(segment.get("end_seconds"))
        except (TypeError, ValueError):
            continue
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        if seg_end > start_seconds and seg_start < end_seconds:
            parts.append(text)
    return " ".join(parts).strip()


def _to_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _clean_text(value: Any, max_length: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text[:max_length]


def _clean_list(value: Any, max_items: int) -> list[str]:
    if not isinstance(value, list):
        return []
    cleaned: list[str] = []
    for item in value:
        text = _clean_text(item, 80)
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= max_items:
            break
    return cleaned


def _hex_color(value: Any, default: str | None) -> str | None:
    if isinstance(value, str):
        text = value.strip().upper()
        if len(text) == 7 and text.startswith("#") and all(ch in "0123456789ABCDEF" for ch in text[1:]):
            return text
        if len(text) == 4 and text.startswith("#") and all(ch in "0123456789ABCDEF" for ch in text[1:]):
            return "#" + "".join(ch * 2 for ch in text[1:])
    return default


def _round_optional(value: Any, digits: int = 3) -> float | None:
    if value is None:
        return None
    number = _to_float(value, float("nan"))
    if number != number:
        return None
    return round(number, digits)


def _shot_type(fallback_scale: Any) -> str:
    if isinstance(fallback_scale, str):
        return _SHOT_FROM_SCALE.get(fallback_scale, "other")
    return "other"


def _fallback_queries(
    shot_type: str, role: str, measured: dict[str, Any]
) -> tuple[str, str]:
    palette = _clean_list(measured.get("palette"), 2)
    colors = " and ".join(palette)
    read_shot = shot_type.replace("_", " ")
    semantic = f"{role} moment: {read_shot}"
    visual_parts = [read_shot]
    subject = measured.get("subject")
    if subject and subject != "unknown":
        visual_parts.append(f"with {subject}")
    if colors:
        visual_parts.append(f"colors {colors}")
    return semantic[:500], ", ".join(visual_parts)[:500]


def build_blueprint(
    *,
    duration_seconds: float,
    width: int,
    height: int,
    fps: float,
    orientation: str,
    title: str | None,
    measured_segments: list[dict[str, Any]],
    gemini_result: Any,
    transcript: list[dict[str, Any]],
    audio: dict[str, Any],
    model: str,
    generated_at: str,
    transcript_language: str | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    """Merge measured facts with Gemini semantic output into a validated blueprint."""
    if not measured_segments:
        raise BlueprintError("There are no measured segments to build a blueprint from.")
    payload = (
        gemini_result.model_dump()
        if hasattr(gemini_result, "model_dump")
        else dict(gemini_result or {})
    )
    gemini_segments: dict[int, dict[str, Any]] = {}
    for item in payload.get("segments") or []:
        if isinstance(item, dict) and "index" in item:
            try:
                gemini_segments[int(item["index"])] = item
            except (TypeError, ValueError):
                continue

    segments_out: list[dict[str, Any]] = []
    for position, segment in enumerate(measured_segments):
        index = int(segment.get("index", position))
        start = max(0.0, _to_float(segment.get("start_seconds"), 0.0))
        end = _to_float(segment.get("end_seconds"), 0.0)
        if end <= start:
            raise BlueprintError(f"Segment {index} has an invalid time range.")
        seg_duration = round(end - start, 3)
        gemini_segment = gemini_segments.get(index) or {}

        shot_type = _clean_text(gemini_segment.get("shot_type"), 60) or _shot_type(
            segment.get("shot_scale")
        )
        role = _clean_text(gemini_segment.get("role"), 40).lower() or "other"
        if role not in VALID_ROLES:
            role = "other"
        energy = _clean_text(gemini_segment.get("energy"), 20).lower() or "medium"
        if energy not in VALID_ENERGIES:
            energy = "medium"

        transcript_text = transcript_for_range(transcript, start, end)

        screen_position = segment.get("screen_position")
        if screen_position not in VALID_POSITIONS:
            screen_position = "unknown"
        subject = _clean_text(segment.get("subject"), 40) or "unknown"
        framing = {
            "subject": subject,
            "screen_position": screen_position,
            "headroom": _round_optional(segment.get("headroom")),
            "face_coverage": _round_optional(segment.get("face_coverage")),
        }
        motion_raw = segment.get("camera_motion") or {}
        motion = {
            "type": _clean_text(motion_raw.get("type"), 40) or "static",
            "intensity": round(_clamp(_to_float(motion_raw.get("intensity"), 0.0), 0.0, 1.0), 3),
        }
        zoom_raw = segment.get("zoom") or {}
        start_scale = max(0.1, _to_float(zoom_raw.get("start_scale"), 1.0))
        end_scale = max(0.1, _to_float(zoom_raw.get("end_scale"), 1.0))
        zoom = {"start_scale": round(start_scale, 3), "end_scale": round(end_scale, 3)}

        # On-screen text: Gemini returns fractions of the segment; code turns them into seconds.
        on_screen_text: list[dict[str, Any]] = []
        for item in gemini_segment.get("on_screen_text") or []:
            if not isinstance(item, dict):
                continue
            text = _clean_text(item.get("text"), 500)
            if not text:
                continue
            visible_from = _clamp(_to_float(item.get("visible_from_fraction"), 0.0), 0.0, 1.0)
            visible_to = _clamp(_to_float(item.get("visible_to_fraction"), 1.0), 0.0, 1.0)
            if visible_to <= visible_from:
                visible_to = min(1.0, visible_from + 0.05)
                if visible_to <= visible_from:
                    visible_from = max(0.0, visible_to - 0.05)
            text_start = round(start + visible_from * seg_duration, 3)
            text_end = round(start + visible_to * seg_duration, 3)
            text_end = min(text_end, round(end, 3))
            if text_end <= text_start:
                text_start = round(max(start, end - 0.1), 3)
                text_end = round(end, 3)
            on_screen_text.append(
                {
                    "text": text,
                    "role": _clean_text(item.get("role"), 30) or "other",
                    "position": {
                        "x": round(_clamp(_to_float(item.get("position_x"), 0.5), 0.0, 1.0), 3),
                        "y": round(_clamp(_to_float(item.get("position_y"), 0.75), 0.0, 1.0), 3),
                    },
                    "font": {
                        "family_class": _clean_text(item.get("family_class"), 30) or "bold_sans",
                        "uppercase": bool(item.get("uppercase", True)),
                        "size_ratio": round(
                            _clamp(_to_float(item.get("size_ratio"), 0.07), 0.02, 0.3), 3
                        ),
                    },
                    "animation": _clean_text(item.get("animation"), 30) or "none",
                    "color": _hex_color(item.get("color"), "#FFFFFF"),
                    "highlight_color": _hex_color(item.get("highlight_color"), None),
                    "start_seconds": text_start,
                    "end_seconds": text_end,
                }
            )

        beat_markers = sorted(
            round(float(marker), 2)
            for marker in (audio.get("beat_markers") or [])
            if isinstance(marker, (int, float)) and start <= float(marker) < end
        )
        segment_audio = {
            "speech": bool(transcript_text),
            "music": bool(audio.get("background_audio_present")),
            "beat_markers": beat_markers,
            "sfx": [],
        }

        semantic_query = _clean_text(gemini_segment.get("semantic_query"), 300)
        visual_query = _clean_text(gemini_segment.get("visual_query"), 300)
        fallback_semantic, fallback_visual = _fallback_queries(shot_type, role, segment)
        must_include = _clean_list(gemini_segment.get("must_include"), 6)
        if not must_include and framing["subject"] == "person":
            must_include = ["person"]
        target_orientation = orientation if orientation in VALID_ORIENTATIONS else "any"

        segments_out.append(
            {
                "index": index,
                "start_seconds": round(start, 3),
                "end_seconds": round(end, 3),
                "duration_seconds": seg_duration,
                "shot_type": shot_type,
                "framing": framing,
                "camera_motion": motion,
                "zoom": zoom,
                "transition_in": {"type": "cut", "duration_seconds": 0.0},
                "transition_out": {"type": "cut", "duration_seconds": 0.0},
                "on_screen_text": on_screen_text,
                "audio": segment_audio,
                "content": {"transcript": transcript_text, "role": role},
                "replacement_requirement": {
                    "semantic_query": semantic_query or fallback_semantic,
                    "visual_query": visual_query or fallback_visual,
                    "must_include": must_include,
                    "avoid": _clean_list(gemini_segment.get("avoid"), 6),
                    "orientation": target_orientation,
                    "min_source_seconds": round(seg_duration, 2),
                    "energy": energy,
                },
                "measured": {
                    "palette": _clean_list(segment.get("palette"), 5),
                    "brightness": segment.get("brightness"),
                    "face_count": int(_to_float(segment.get("face_count"), 0)),
                    "shot_scale": segment.get("shot_scale"),
                    "face_coverage": _round_optional(segment.get("face_coverage")),
                    "motion_energy": _round_optional(segment.get("motion_energy")),
                    "zoom_delta": _round_optional(segment.get("zoom_delta")),
                },
            }
        )

    # Keep indices contiguous even if the detector returned unusual indexes.
    for new_index, item in enumerate(segments_out):
        item["index"] = new_index

    summary_in = payload.get("summary") or {}
    structure = [
        _clean_text(item, 40).lower()
        for item in (summary_in.get("structure") or [])
        if isinstance(item, str)
    ]
    structure = [item for item in structure if item][:10]
    summary = {
        "topic": _clean_text(summary_in.get("topic"), 160) or (title or "Reference video"),
        "hook": _clean_text(summary_in.get("hook"), 500),
        "conclusion": _clean_text(summary_in.get("conclusion"), 500),
        "structure": structure,
    }

    captions_in = payload.get("captions") or {}
    captions = {
        "present": bool(captions_in.get("present", False)),
        "style": {
            "preset": _clean_text(captions_in.get("preset"), 40) or "none",
            "uppercase": bool(captions_in.get("uppercase", True)),
        },
        "summary": _clean_text(captions_in.get("summary"), 500),
    }

    audio_in = payload.get("audio_summary") or {}
    music_style = _clean_text(audio_in.get("music_style"), 80)
    if music_style.lower() in ("", "none", "n/a", "null", "no music"):
        music_style = None
    has_voiceover = any(str(item.get("text") or "").strip() for item in transcript)
    bpm = audio.get("music_bpm") if audio.get("has_audio") else None
    audio_summary = {
        "has_voiceover": bool(has_voiceover),
        "music_bpm": float(bpm) if isinstance(bpm, (int, float)) else None,
        "music_style": music_style if audio.get("background_audio_present") else None,
        "sfx_count": int(audio.get("sfx_count") or 0),
        "background_audio_present": bool(audio.get("background_audio_present")),
        "background_db": _round_optional(audio.get("background_db"), 1),
    }

    canvas_fps = _to_float(fps, 30.0)
    if canvas_fps <= 0:
        canvas_fps = 30.0
    document = {
        "schema_version": "1.0",
        "duration_seconds": round(float(duration_seconds), 3),
        "canvas": {
            "width": int(width),
            "height": int(height),
            "fps": round(canvas_fps, 3),
            "aspect_ratio": aspect_ratio(int(width), int(height)),
        },
        "summary": summary,
        "pacing": build_pacing(segments_out),
        "segments": segments_out,
        "captions": captions,
        "audio_summary": audio_summary,
        "metadata": {
            "model": model,
            "generated_at": generated_at,
            "transcript_language": transcript_language,
            "transcript_segments": len(transcript),
            "notes": notes or [],
        },
    }
    try:
        validated = BlueprintDocument.model_validate(document)
    except ValidationError as exc:
        raise BlueprintError(str(exc)) from exc
    return validated.model_dump(mode="json")

"""Production Studio timeline edits: clip trims, audio, transitions and captions.

Edits patch the standard timeline JSON. Clip timings stay sequential after a
trim, captions clamp to the new duration, and the result is validated against
the timeline schema.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.schemas.recreation import (
    CaptionPosition,
    CaptionStyle,
    TimelineDocument,
)


class StudioError(Exception):
    """Raised when a timeline edit is not valid."""


def _scaled_zoom(
    zoom: list[dict[str, Any]], old_span: float, new_span: float
) -> list[dict[str, Any]]:
    if not zoom:
        return []
    if old_span <= 0.001:
        return [dict(zoom[0], at_seconds=0.0)]
    scaled: list[dict[str, Any]] = []
    for point in zoom:
        at = float(point.get("at_seconds", 0.0)) * new_span / old_span
        at = round(max(0.0, min(new_span, at)), 3)
        scaled.append({"at_seconds": at, "scale": point.get("scale", 1.0)})
    scaled.sort(key=lambda item: item["at_seconds"])
    if len(scaled) >= 2:
        scaled[0]["at_seconds"] = 0.0
        scaled[-1]["at_seconds"] = round(new_span, 3)
    else:
        scaled[0]["at_seconds"] = 0.0
    return scaled


def apply_timeline_edits(
    document: dict[str, Any],
    edits: dict[str, Any],
    asset_durations: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    """Apply validated TimelineEdits (as a JSON dict) to a timeline document."""
    try:
        timeline = TimelineDocument.model_validate(document)
    except ValidationError as exc:
        raise StudioError(str(exc)) from exc
    data = timeline.model_dump(mode="json")
    durations = asset_durations or {}

    clip_edits = edits.get("clip_edits") or []
    if clip_edits:
        by_id = {str(item["clip_id"]): item for item in clip_edits}
        known = {clip["id"] for clip in data["clips"]}
        unknown = sorted(set(by_id) - known)
        if unknown:
            raise StudioError(f"Unknown clip: {unknown[0]}.")
        cursor = 0.0
        for clip in data["clips"]:
            edit = by_id.get(clip["id"])
            source = clip["source"]
            old_start = float(clip["timeline_start_seconds"])
            old_end = float(clip["timeline_end_seconds"])
            old_span = max(0.001, old_end - old_start)
            if edit is not None:
                if edit.get("source_start_seconds") is not None:
                    source["source_start_seconds"] = round(
                        float(edit["source_start_seconds"]), 3
                    )
                if edit.get("source_end_seconds") is not None:
                    source["source_end_seconds"] = round(
                        float(edit["source_end_seconds"]), 3
                    )
                if edit.get("volume") is not None:
                    clip["volume"] = round(float(edit["volume"]), 3)
                if edit.get("transition_out") is not None:
                    transition = edit["transition_out"]
                    transition_type = str(transition.get("type") or "cut")
                    if transition_type not in ("cut", "fade"):
                        raise StudioError("Transitions must be cut or fade.")
                    duration = (
                        float(transition.get("duration_seconds") or 0.0)
                        if transition_type == "fade"
                        else 0.0
                    )
                    clip["transition_out"] = {
                        "type": transition_type,
                        "duration_seconds": round(max(0.0, min(1.0, duration)), 3),
                    }
            start = float(source["source_start_seconds"])
            end = float(source["source_end_seconds"])
            if end - start < 0.05:
                raise StudioError(f"Clip {clip['id']} must keep at least 0.05 s of footage.")
            footage_duration = durations.get(str(source["footage_id"]))
            if footage_duration is not None and end > float(footage_duration) + 0.06:
                raise StudioError(
                    f"Clip {clip['id']} ends at {end:.2f} s but the footage is only "
                    f"{float(footage_duration):.2f} s long."
                )
            new_span = round(end - start, 3)
            clip["zoom"] = _scaled_zoom(clip.get("zoom") or [], old_span, new_span)
            clip["timeline_start_seconds"] = round(cursor, 3)
            clip["timeline_end_seconds"] = round(cursor + new_span, 3)
            cursor = clip["timeline_end_seconds"]
        data["duration_seconds"] = round(cursor, 3)

    duration = float(data["duration_seconds"])
    style_before = dict(data["captions"].get("style") or {})
    style_update = edits.get("caption_style") or {}
    if style_update:
        merged = dict(style_before)
        for key, value in style_update.items():
            merged[key] = value
        try:
            style = CaptionStyle.model_validate(merged).model_dump(mode="json")
        except ValidationError as exc:
            raise StudioError(str(exc)) from exc
        data["captions"]["style"] = style
    style = data["captions"].get("style") or {}
    highlight_color = style.get("highlight_color") or "#FFD400"

    existing_segments = data["captions"].get("segments") or []
    if edits.get("captions") is not None:
        if existing_segments:
            position = dict(existing_segments[0].get("position") or {})
        else:
            position = {"x": 0.5, "y": 0.78, "anchor": "center"}
        rebuilt: list[dict[str, Any]] = []
        for item in sorted(edits["captions"], key=lambda entry: entry["start_seconds"]):
            start = round(float(item["start_seconds"]), 3)
            end = round(float(item["end_seconds"]), 3)
            if start >= duration - 0.01:
                raise StudioError(
                    "A caption starts after the end of the timeline. Move it earlier."
                )
            end = min(end, duration)
            if end <= start:
                raise StudioError("Caption end_seconds must be after start_seconds.")
            rebuilt.append(
                {
                    "start_seconds": start,
                    "end_seconds": end,
                    "text": str(item["text"]).strip(),
                    "words": [],
                    "position": dict(position),
                    "animation": {"in": "none", "out": "none"},
                    "highlight": {"mode": "word", "color": highlight_color},
                }
            )
        data["captions"]["segments"] = rebuilt
    else:
        clamped: list[dict[str, Any]] = []
        for segment in existing_segments:
            start = float(segment["start_seconds"])
            end = min(float(segment["end_seconds"]), duration)
            if start >= duration - 0.01:
                continue
            if end <= start:
                continue
            updated = dict(segment)
            updated["start_seconds"] = round(start, 3)
            updated["end_seconds"] = round(end, 3)
            clamped.append(updated)
        data["captions"]["segments"] = clamped

    for segment in data["captions"].get("segments") or []:
        highlight = segment.get("highlight") or {"mode": "none", "color": None}
        if highlight.get("mode") != "none":
            highlight["color"] = highlight_color
            segment["highlight"] = highlight
        segment["position"] = CaptionPosition.model_validate(
            segment.get("position") or {}
        ).model_dump(mode="json")

    try:
        validated = TimelineDocument.model_validate(data)
    except ValidationError as exc:
        raise StudioError(str(exc)) from exc
    return validated.model_dump(mode="json")

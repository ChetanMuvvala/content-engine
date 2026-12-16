"""Apply Brand Kit settings to the standard editing timeline.

All styling decisions here are deterministic code. No LLM is used.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from app.schemas.brand import (
    ASPECT_DIMENSIONS,
    SECTION_FIELDS,
    BrandKitSettings,
    BrandOverlaySlot,
)
from app.schemas.recreation import TimelineDocument


class BrandError(Exception):
    """Raised when a brand kit cannot be applied to a timeline."""


def settings_from_row(row: dict[str, Any]) -> dict[str, Any]:
    """Normalize the JSONB section columns of a brand_kits row."""
    raw = {field: row.get(field) or {} for field in SECTION_FIELDS}
    return BrandKitSettings.model_validate(raw).model_dump(mode="json")


def kit_payload(row: dict[str, Any]) -> dict[str, Any]:
    """Compact payload passed to the timeline builder and stored in job data."""
    return {"id": str(row["id"]), "settings": settings_from_row(row)}


def format_dimensions(fmt: dict[str, Any]) -> dict[str, Any]:
    aspect = str(fmt.get("aspect_ratio") or "9:16")
    width, height = ASPECT_DIMENSIONS.get(aspect, ASPECT_DIMENSIONS["9:16"])
    return {
        "width": width,
        "height": height,
        "aspect_ratio": aspect,
        "fps": float(fmt.get("fps") or 30.0),
        "background": str(fmt.get("background") or "#0A0A0A"),
    }


def _resolve_overlay(
    slot: BrandOverlaySlot, kind: str, assets_by_id: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    if not slot.enabled or slot.asset_id is None:
        return None
    asset = assets_by_id.get(str(slot.asset_id))
    if asset is None or asset.get("kind") != kind:
        return None
    key = asset.get("storage_key")
    if not key:
        return None
    return {
        "asset_id": str(asset["id"]),
        "storage_key": key,
    }


def apply_brand_to_timeline(
    document: dict[str, Any],
    kit: dict[str, Any],
    assets: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return a new timeline document with the Brand Kit applied.

    `kit` is the payload from `kit_payload` (id + normalized settings).
    `assets` are brand_assets rows for that kit. Missing or disabled assets
    are skipped; nothing fake is added.
    """
    try:
        settings = BrandKitSettings.model_validate(kit.get("settings") or {})
        timeline = TimelineDocument.model_validate(document)
    except ValidationError as exc:
        raise BrandError(str(exc)) from exc
    kit_id = str(kit.get("id") or "") or timeline.brand.brand_kit_id
    data = timeline.model_dump(mode="json")
    assets_by_id = {str(asset["id"]): asset for asset in assets}

    applied: list[str] = ["canvas", "captions_style", "transition"]
    data["canvas"] = format_dimensions(settings.default_format.model_dump(mode="json"))

    caption_style = settings.caption_style.model_dump(mode="json")
    data["captions"]["style"] = caption_style
    position = settings.text_position.model_dump(mode="json")
    for segment in data["captions"].get("segments") or []:
        segment["position"] = dict(position)
        highlight = segment.get("highlight") or {"mode": "none", "color": None}
        if highlight.get("mode") != "none":
            highlight["color"] = caption_style.get("highlight_color")
            segment["highlight"] = highlight

    style = settings.editing_style
    transition = {
        "type": style.default_transition,
        "duration_seconds": (
            round(float(style.transition_duration), 3)
            if style.default_transition == "fade"
            else 0.0
        ),
    }
    for clip in data["clips"]:
        clip["transition_out"] = dict(transition)

    duration = float(data["duration_seconds"])
    overlays = [
        overlay
        for overlay in data.get("overlays") or []
        if overlay.get("id") not in ("brand_logo", "brand_watermark")
    ]
    logo_overlay = _resolve_overlay(settings.logo, "logo", assets_by_id)
    if logo_overlay is not None:
        overlaps = settings.logo
        overlays.append(
            {
                "id": "brand_logo",
                "asset_kind": "logo",
                "brand_asset_id": logo_overlay["asset_id"],
                "storage_key": logo_overlay["storage_key"],
                "start_seconds": 0.0,
                "end_seconds": duration,
                "position": overlaps.position.model_dump(mode="json"),
                "size": {"width": overlaps.width},
                "opacity": overlaps.opacity,
            }
        )
        applied.append("logo")
    watermark_overlay = _resolve_overlay(settings.watermark, "watermark", assets_by_id)
    if watermark_overlay is not None:
        slot = settings.watermark
        overlays.append(
            {
                "id": "brand_watermark",
                "asset_kind": "watermark",
                "brand_asset_id": watermark_overlay["asset_id"],
                "storage_key": watermark_overlay["storage_key"],
                "start_seconds": 0.0,
                "end_seconds": duration,
                "position": slot.position.model_dump(mode="json"),
                "size": {"width": slot.width},
                "opacity": slot.opacity,
            }
        )
        applied.append("watermark")
    data["overlays"] = overlays

    metadata = dict(data.get("metadata") or {})
    metadata.pop("brand_intro", None)
    metadata.pop("brand_outro", None)
    intro_outro = settings.intro_outro
    if intro_outro.use_intro and intro_outro.intro_asset_id is not None:
        asset = assets_by_id.get(str(intro_outro.intro_asset_id))
        if asset is not None and asset.get("kind") == "intro" and asset.get("storage_key"):
            metadata["brand_intro"] = {
                "asset_id": str(asset["id"]),
                "storage_key": asset["storage_key"],
                "name": asset.get("name") or "Intro",
            }
            applied.append("intro")
    if intro_outro.use_outro and intro_outro.outro_asset_id is not None:
        asset = assets_by_id.get(str(intro_outro.outro_asset_id))
        if asset is not None and asset.get("kind") == "outro" and asset.get("storage_key"):
            metadata["brand_outro"] = {
                "asset_id": str(asset["id"]),
                "storage_key": asset["storage_key"],
                "name": asset.get("name") or "Outro",
            }
            applied.append("outro")
    data["metadata"] = metadata
    data["brand"] = {"brand_kit_id": kit_id, "applied": applied}
    try:
        return TimelineDocument.model_validate(data).model_dump(mode="json")
    except ValidationError as exc:
        raise BrandError(str(exc)) from exc


def strip_brand_from_timeline(document: dict[str, Any]) -> dict[str, Any]:
    """Remove Brand Kit styling links when a content item clears its kit."""
    try:
        timeline = TimelineDocument.model_validate(document)
    except ValidationError as exc:
        raise BrandError(str(exc)) from exc
    data = timeline.model_dump(mode="json")
    data["overlays"] = [
        overlay
        for overlay in data.get("overlays") or []
        if overlay.get("id") not in ("brand_logo", "brand_watermark")
    ]
    metadata = dict(data.get("metadata") or {})
    metadata.pop("brand_intro", None)
    metadata.pop("brand_outro", None)
    data["metadata"] = metadata
    data["brand"] = {"brand_kit_id": None, "applied": []}
    return TimelineDocument.model_validate(data).model_dump(mode="json")

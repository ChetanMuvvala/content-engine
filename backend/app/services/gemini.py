"""Gemini helper for footage description, category and tags (structured JSON)."""

from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

import httpx
from pydantic import BaseModel, Field, field_validator

from app.core.config import Settings
from app.services.clips import CONTENT_TYPES as CLIP_CONTENT_TYPES

logger = logging.getLogger(__name__)

ALLOWED_CATEGORIES = [
    "talking_head",
    "b_roll",
    "product",
    "tutorial",
    "interview",
    "event",
    "lifestyle",
    "testimonial",
    "other",
]


class GeminiError(Exception):
    """Raised when the Gemini API is not configured or returns unusable output."""


class SceneNote(BaseModel):
    index: int = Field(ge=0)
    description: str = Field(default="")
    shot_type: str | None = None

    @field_validator("description", "shot_type", mode="before")
    @classmethod
    def _clean(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class FootageAnalysis(BaseModel):
    title: str = Field(default="")
    description: str = Field(default="")
    category: str = Field(default="other")
    tags: list[str] = Field(default_factory=list)
    scenes: list[SceneNote] = Field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def _clean_tags(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        cleaned: list[str] = []
        for item in value:
            if isinstance(item, str):
                tag = item.strip().lower()[:40]
                if tag and tag not in cleaned:
                    cleaned.append(tag)
        return cleaned[:12]

    @field_validator("category", mode="before")
    @classmethod
    def _clean_category(cls, value: Any) -> str:
        if isinstance(value, str):
            category = value.strip().lower().replace(" ", "_")
            if category in ALLOWED_CATEGORIES:
                return category
        return "other"


_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "description": {"type": "STRING"},
        "category": {"type": "STRING", "enum": ALLOWED_CATEGORIES},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "index": {"type": "INTEGER"},
                    "description": {"type": "STRING"},
                    "shot_type": {"type": "STRING"},
                },
                "required": ["index"],
            },
        },
    },
    "required": ["title", "description", "category", "tags"],
}


def _prompt(*, filename: str, transcript: str, scenes: list[dict[str, Any]]) -> str:
    scene_lines = "\n".join(
        f"- scene {scene['index']}: {scene['start_seconds']:.2f}s to {scene['end_seconds']:.2f}s"
        for scene in scenes[:60]
    ) or "(no scene data)"
    transcript_excerpt = transcript[:8000] if transcript else "(no speech detected)"
    return (
        "You describe short-form video footage so an editor can search it by meaning.\n"
        "Base every statement on the filename, transcript and scene timing facts. "
        "If there is no speech and no visual detail, stay generic and do not invent facts.\n\n"
        f"Filename: {filename}\n\n"
        f"Transcript:\n{transcript_excerpt}\n\n"
        f"Scene cuts:\n{scene_lines}\n\n"
        "Return JSON with:\n"
        "- title: short descriptive title, at most 80 characters\n"
        "- description: 1-3 plain sentences about what happens and what it could be used for\n"
        f"- category: one of {', '.join(ALLOWED_CATEGORIES)}\n"
        "- tags: up to 10 short lowercase keywords\n"
        "- scenes: for each scene index, a short visual description and shot_type "
        "(for example close_up, wide, b_roll, screen_recording, product)\n"
    )


async def analyze_footage(
    settings: Settings,
    *,
    filename: str,
    transcript: str,
    scenes: list[dict[str, Any]],
) -> FootageAnalysis:
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not configured.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": _prompt(filename=filename, transcript=transcript, scenes=scenes)}
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": _RESPONSE_SCHEMA,
        },
    }
    async with httpx.AsyncClient(timeout=90.0) as client:
        response = await client.post(
            url,
            params={"key": settings.gemini_api_key},
            json=body,
            headers={"Content-Type": "application/json"},
        )
    if response.status_code != 200:
        raise GeminiError(f"Gemini request failed (HTTP {response.status_code}): {response.text[:200]}")
    try:
        payload = response.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        return FootageAnalysis.model_validate(json.loads(text))
    except Exception as exc:  # noqa: BLE001
        raise GeminiError(f"Gemini returned invalid JSON: {exc}") from exc


class ClipCandidate(BaseModel):
    """One rough clip idea from Gemini. Validation and snapping happen in services.clips."""

    title: str = ""
    description: str = ""
    content_type: str = "other"
    start_seconds: float = 0.0
    end_seconds: float = 0.0
    score: float | None = None
    rationale: str = ""


class ClipSuggestions(BaseModel):
    clips: list[ClipCandidate] = Field(default_factory=list)


_CLIP_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "clips": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "description": {"type": "STRING"},
                    "content_type": {"type": "STRING", "enum": list(CLIP_CONTENT_TYPES)},
                    "start_seconds": {"type": "NUMBER"},
                    "end_seconds": {"type": "NUMBER"},
                    "score": {"type": "NUMBER"},
                    "rationale": {"type": "STRING"},
                },
                "required": ["title", "start_seconds", "end_seconds", "content_type"],
            },
        }
    },
    "required": ["clips"],
}


def _clips_prompt(
    *,
    segments: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    duration_seconds: float,
    min_seconds: float,
    max_seconds: float,
    max_clips: int,
) -> str:
    lines: list[str] = []
    used = 0
    truncated = False
    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        line = (
            f"[{float(segment['start_seconds']):.2f} - "
            f"{float(segment['end_seconds']):.2f}] {text}"
        )
        if used + len(line) > 60000:
            truncated = True
            break
        lines.append(line)
        used += len(line)
    transcript_block = "\n".join(lines) or "(no transcript lines)"
    scene_lines = "\n".join(
        f"- scene {scene['index']}: {scene['start_seconds']:.2f}s to {scene['end_seconds']:.2f}s"
        for scene in scenes[:80]
    ) or "(no scene cuts)"
    note = "\n(The transcript is truncated; only use the lines shown.)" if truncated else ""
    return (
        "You find short, self-contained clips inside a long-form video for social media.\n"
        f"Video duration: {duration_seconds:.2f} seconds.\n"
        f"Choose up to {max_clips} clips. Each clip must last between {min_seconds:g} and "
        f"{max_seconds:g} seconds. Clips must not overlap.\n"
        "Use only the timestamped transcript below. Start and end times must match the start "
        "and end times of transcript lines. Pick complete thoughts with a strong hook or a "
        "clear payoff. Do not invent facts.\n\n"
        f"Transcript lines [start - end] text:{note}\n{transcript_block}\n\n"
        f"Scene cuts:\n{scene_lines}\n\n"
        "Return JSON with a clips array. For each clip:\n"
        "- title: short title, at most 80 characters\n"
        "- description: 1-2 plain sentences about what the clip says\n"
        f"- content_type: one of {', '.join(CLIP_CONTENT_TYPES)}\n"
        "- start_seconds, end_seconds: numbers from transcript line boundaries\n"
        "- score: number from 0 to 1 for how well the clip can stand alone\n"
        "- rationale: one short sentence about why the clip works\n"
    )


async def suggest_clips(
    settings: Settings,
    *,
    segments: list[dict[str, Any]],
    scenes: list[dict[str, Any]],
    duration_seconds: float,
    min_seconds: float,
    max_seconds: float,
    max_clips: int,
) -> ClipSuggestions:
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not configured.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {
                        "text": _clips_prompt(
                            segments=segments,
                            scenes=scenes,
                            duration_seconds=duration_seconds,
                            min_seconds=min_seconds,
                            max_seconds=max_seconds,
                            max_clips=max_clips,
                        )
                    }
                ],
            }
        ],
        "generationConfig": {
            "temperature": 0.3,
            "responseMimeType": "application/json",
            "responseSchema": _CLIP_RESPONSE_SCHEMA,
        },
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            url,
            params={"key": settings.gemini_api_key},
            json=body,
            headers={"Content-Type": "application/json"},
        )
    if response.status_code != 200:
        raise GeminiError(
            f"Gemini request failed (HTTP {response.status_code}): {response.text[:200]}"
        )
    try:
        payload = response.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        return ClipSuggestions.model_validate(json.loads(text))
    except Exception as exc:  # noqa: BLE001
        raise GeminiError(f"Gemini returned invalid JSON: {exc}") from exc


# --------------------------------------------------------------------------- #
# Reference analysis (Phase 4)
# --------------------------------------------------------------------------- #

REFERENCE_SHOT_TYPES = [
    "talking_head_closeup",
    "talking_head_medium",
    "talking_head_wide",
    "b_roll",
    "screen_recording",
    "product_closeup",
    "text_card",
    "graphic",
    "presentation",
    "interview",
    "other",
]
REFERENCE_ROLES = [
    "hook",
    "context",
    "problem",
    "proof",
    "insight",
    "story",
    "cta",
    "transition",
    "other",
]
REFERENCE_ENERGIES = ["low", "medium", "high"]
REFERENCE_FAMILY_CLASSES = ["bold_sans", "clean_sans", "serif", "mono", "handwritten"]
REFERENCE_ANIMATIONS = ["none", "pop", "fade", "slide_in", "typewriter", "bounce"]
REFERENCE_TEXT_ROLES = ["hook", "emphasis", "caption", "label", "cta", "other"]
REFERENCE_CAPTION_PRESETS = ["word_highlight", "block", "karaoke", "none"]


def _clamp(value: Any, low: float, high: float, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return max(low, min(high, number))


def _clean_hex(value: Any, default: str | None) -> str | None:
    if isinstance(value, str):
        text = value.strip().upper()
        if re.fullmatch(r"#[0-9A-F]{6}", text):
            return text
        if re.fullmatch(r"#[0-9A-F]{3}", text):
            return "#" + "".join(ch * 2 for ch in text[1:])
    return default


class ReferenceSummaryOut(BaseModel):
    topic: str = ""
    hook: str = ""
    conclusion: str = ""
    structure: list[str] = Field(default_factory=list)

    @field_validator("topic", "hook", "conclusion", mode="before")
    @classmethod
    def _clean(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value


class ReferenceTextOut(BaseModel):
    """One on-screen text block. Times are fractions of the segment (0..1)."""

    text: str = ""
    role: str = "other"
    visible_from_fraction: float = 0.0
    visible_to_fraction: float = 1.0
    position_x: float = 0.5
    position_y: float = 0.75
    family_class: str = "bold_sans"
    uppercase: bool = True
    size_ratio: float = 0.07
    animation: str = "none"
    color: str = "#FFFFFF"
    highlight_color: str | None = None

    @field_validator("text", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("role", "family_class", "animation", mode="before")
    @classmethod
    def _clean_token(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_") or "other"
        return value

    @field_validator("visible_from_fraction", "visible_to_fraction", mode="before")
    @classmethod
    def _clean_fraction(cls, value: Any) -> float:
        return round(_clamp(value, 0.0, 1.0, 0.0), 3)

    @field_validator("position_x", "position_y", mode="before")
    @classmethod
    def _clean_position(cls, value: Any) -> float:
        return round(_clamp(value, 0.0, 1.0, 0.5), 3)

    @field_validator("size_ratio", mode="before")
    @classmethod
    def _clean_size(cls, value: Any) -> float:
        return round(_clamp(value, 0.02, 0.3, 0.07), 3)

    @field_validator("color", mode="before")
    @classmethod
    def _clean_color(cls, value: Any) -> str:
        return _clean_hex(value, "#FFFFFF") or "#FFFFFF"

    @field_validator("highlight_color", mode="before")
    @classmethod
    def _clean_highlight(cls, value: Any) -> str | None:
        return _clean_hex(value, None)


class ReferenceSegmentOut(BaseModel):
    index: int = Field(ge=0)
    shot_type: str = "other"
    role: str = "other"
    energy: str = "medium"
    visual_query: str = ""
    semantic_query: str = ""
    must_include: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    captions_visible: bool = False
    on_screen_text: list[ReferenceTextOut] = Field(default_factory=list)

    @field_validator("shot_type", "role", "energy", mode="before")
    @classmethod
    def _clean_token(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_") or "other"
        return value

    @field_validator("visual_query", "semantic_query", mode="before")
    @classmethod
    def _clean_text(cls, value: Any) -> Any:
        if isinstance(value, str):
            return " ".join(value.split())[:400]
        return value

    @field_validator("must_include", "avoid", mode="before")
    @classmethod
    def _clean_list(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        cleaned: list[str] = []
        for item in value:
            if isinstance(item, str):
                text = " ".join(item.split())[:80]
                if text and text not in cleaned:
                    cleaned.append(text)
        return cleaned[:6]


class ReferenceCaptionsOut(BaseModel):
    present: bool = False
    preset: str = "none"
    uppercase: bool = True
    summary: str = ""

    @field_validator("preset", mode="before")
    @classmethod
    def _clean_preset(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower().replace(" ", "_") or "none"
        return value

    @field_validator("summary", mode="before")
    @classmethod
    def _clean_summary(cls, value: Any) -> Any:
        return " ".join(value.split())[:500] if isinstance(value, str) else value


class ReferenceAudioOut(BaseModel):
    music_style: str | None = None

    @field_validator("music_style", mode="before")
    @classmethod
    def _clean_style(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = " ".join(value.split())[:80]
            return cleaned or None
        return value


def _reference_text_schema() -> dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "text": {"type": "STRING"},
            "role": {"type": "STRING", "enum": REFERENCE_TEXT_ROLES},
            "visible_from_fraction": {"type": "NUMBER"},
            "visible_to_fraction": {"type": "NUMBER"},
            "position_x": {"type": "NUMBER"},
            "position_y": {"type": "NUMBER"},
            "family_class": {"type": "STRING", "enum": REFERENCE_FAMILY_CLASSES},
            "uppercase": {"type": "BOOLEAN"},
            "size_ratio": {"type": "NUMBER"},
            "animation": {"type": "STRING", "enum": REFERENCE_ANIMATIONS},
            "color": {"type": "STRING"},
            "highlight_color": {"type": "STRING"},
        },
        "required": [
            "text",
            "role",
            "visible_from_fraction",
            "visible_to_fraction",
            "position_x",
            "position_y",
            "family_class",
            "uppercase",
            "size_ratio",
            "animation",
            "color",
        ],
    }


_REFERENCE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "summary": {
            "type": "OBJECT",
            "properties": {
                "topic": {"type": "STRING"},
                "hook": {"type": "STRING"},
                "conclusion": {"type": "STRING"},
                "structure": {"type": "ARRAY", "items": {"type": "STRING"}},
            },
            "required": ["topic", "hook", "conclusion", "structure"],
        },
        "segments": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "index": {"type": "INTEGER"},
                    "shot_type": {"type": "STRING", "enum": REFERENCE_SHOT_TYPES},
                    "role": {"type": "STRING", "enum": REFERENCE_ROLES},
                    "energy": {"type": "STRING", "enum": REFERENCE_ENERGIES},
                    "visual_query": {"type": "STRING"},
                    "semantic_query": {"type": "STRING"},
                    "must_include": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "avoid": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "captions_visible": {"type": "BOOLEAN"},
                    "on_screen_text": {
                        "type": "ARRAY",
                        "items": _reference_text_schema(),
                    },
                },
                "required": [
                    "index",
                    "shot_type",
                    "role",
                    "energy",
                    "visual_query",
                    "semantic_query",
                    "must_include",
                    "avoid",
                    "captions_visible",
                    "on_screen_text",
                ],
            },
        },
        "captions": {
            "type": "OBJECT",
            "properties": {
                "present": {"type": "BOOLEAN"},
                "preset": {"type": "STRING", "enum": REFERENCE_CAPTION_PRESETS},
                "uppercase": {"type": "BOOLEAN"},
                "summary": {"type": "STRING"},
            },
            "required": ["present", "preset", "uppercase", "summary"],
        },
        "audio_summary": {
            "type": "OBJECT",
            "properties": {"music_style": {"type": "STRING"}},
            "required": ["music_style"],
        },
    },
    "required": ["summary", "segments", "captions", "audio_summary"],
}


class ReferenceAnalysis(BaseModel):
    summary: ReferenceSummaryOut = Field(default_factory=ReferenceSummaryOut)
    segments: list[ReferenceSegmentOut] = Field(default_factory=list)
    captions: ReferenceCaptionsOut = Field(default_factory=ReferenceCaptionsOut)
    audio_summary: ReferenceAudioOut = Field(default_factory=ReferenceAudioOut)


_FACT_KEYS = (
    "shot_scale",
    "subject",
    "screen_position",
    "headroom",
    "face_coverage",
    "camera_motion",
    "zoom",
    "palette",
    "brightness",
    "motion_energy",
    "face_count",
)


def _reference_prompt(
    *,
    duration_seconds: float,
    width: int,
    height: int,
    orientation: str,
    segments: list[dict[str, Any]],
    transcript: list[dict[str, Any]],
    frame_indexes: set[int],
) -> str:
    facts = []
    for segment in segments[:80]:
        measured = {key: segment.get(key) for key in _FACT_KEYS if segment.get(key) is not None}
        facts.append(
            {
                "index": int(segment.get("index", 0)),
                "start_seconds": round(float(segment["start_seconds"]), 2),
                "end_seconds": round(float(segment["end_seconds"]), 2),
                "duration_seconds": round(
                    float(segment["end_seconds"]) - float(segment["start_seconds"]), 2
                ),
                "measured": measured,
                "has_frame_image": int(segment.get("index", 0)) in frame_indexes,
            }
        )
    lines: list[str] = []
    used = 0
    for item in transcript:
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        line = (
            f"[{float(item['start_seconds']):.2f} - "
            f"{float(item['end_seconds']):.2f}] {text}"
        )
        if used + len(line) > 40000:
            break
        lines.append(line)
        used += len(line)
    transcript_block = "\n".join(lines) or "(no speech transcript)"
    return (
        "You are a short-form video editor. Reverse-engineer the editing structure of a "
        "reference video into a timestamped blueprint that another editor can recreate with "
        "different footage.\n"
        f"Video: {duration_seconds:.2f} seconds, {width}x{height}, {orientation} orientation.\n"
        "Shot boundaries, framing, camera motion, zoom, palette and audio facts below come "
        "from real signal analysis. Do not change the shot boundaries. One still frame per "
        "labelled segment is attached when has_frame_image is true.\n\n"
        "Measured shot list (JSON):\n"
        f"{json.dumps(facts, ensure_ascii=False)}\n\n"
        "Transcript lines [start - end] text:\n"
        f"{transcript_block}\n\n"
        "Return JSON with:\n"
        "- summary.topic: what the video is about in one short sentence\n"
        "- summary.hook: the opening hook in one sentence\n"
        "- summary.conclusion: how the video ends in one sentence\n"
        "- summary.structure: ordered list of story roles, for example [\"hook\",\"problem\",\"proof\",\"cta\"]\n"
        "- segments: one object for every measured segment index, with:\n"
        f"  - shot_type: one of {', '.join(REFERENCE_SHOT_TYPES)}\n"
        f"  - role: one of {', '.join(REFERENCE_ROLES)}\n"
        "  - energy: low, medium or high\n"
        "  - visual_query: short search phrase describing visuals that could replace this shot\n"
        "  - semantic_query: short meaning-level description of what the shot shows or says\n"
        "  - must_include: up to 4 short requirements, for example [\"person\",\"close-up face\"]\n"
        "  - avoid: up to 3 things to avoid in replacement footage\n"
        "  - captions_visible: true when captions or subtitles are burned into the frame\n"
        "  - on_screen_text: every visible text overlay or caption block with exact text, role "
        f"({', '.join(REFERENCE_TEXT_ROLES)}), visible_from_fraction and visible_to_fraction "
        "(0..1 of this segment), position_x and position_y (0..1 from left and top), "
        f"family_class ({', '.join(REFERENCE_FAMILY_CLASSES)}), uppercase, size_ratio "
        "(text height divided by frame height), animation "
        f"({', '.join(REFERENCE_ANIMATIONS)}), color (#RRGGBB), highlight_color (#RRGGBB "
        "or empty string). Use an empty array when no burned-in text or captions are visible; "
        "do not invent text.\n"
        "- captions: present (boolean), preset "
        f"({', '.join(REFERENCE_CAPTION_PRESETS)}), uppercase (boolean), summary\n"
        "- audio_summary.music_style: short phrase describing the music mood, or \"none\"\n"
    )


async def analyze_reference(
    settings: Settings,
    *,
    duration_seconds: float,
    width: int,
    height: int,
    orientation: str,
    segments: list[dict[str, Any]],
    transcript: list[dict[str, Any]],
    frames: list[dict[str, Any]],
) -> ReferenceAnalysis:
    """Ask Gemini for semantic blueprint fields using measured facts and still frames."""
    if not settings.gemini_api_key:
        raise GeminiError("GEMINI_API_KEY is not configured.")
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    frame_indexes = {int(frame["index"]) for frame in frames}
    parts: list[dict[str, Any]] = [
        {
            "text": _reference_prompt(
                duration_seconds=duration_seconds,
                width=width,
                height=height,
                orientation=orientation,
                segments=segments,
                transcript=transcript,
                frame_indexes=frame_indexes,
            )
        }
    ]
    for frame in frames:
        parts.append(
            {
                "text": (
                    f"Still frame of segment {int(frame['index'])} "
                    f"at {float(frame.get('timestamp', 0.0)):.2f}s:"
                )
            }
        )
        parts.append(
            {
                "inline_data": {
                    "mime_type": frame.get("mime", "image/jpeg"),
                    "data": base64.b64encode(frame["data"]).decode("ascii"),
                }
            }
        )
    body = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": _REFERENCE_RESPONSE_SCHEMA,
        },
    }
    async with httpx.AsyncClient(timeout=180.0) as client:
        response = await client.post(
            url,
            params={"key": settings.gemini_api_key},
            json=body,
            headers={"Content-Type": "application/json"},
        )
    if response.status_code != 200:
        raise GeminiError(
            f"Gemini request failed (HTTP {response.status_code}): {response.text[:200]}"
        )
    try:
        payload = response.json()
        text = payload["candidates"][0]["content"]["parts"][0]["text"]
        return ReferenceAnalysis.model_validate(json.loads(text))
    except Exception as exc:  # noqa: BLE001
        raise GeminiError(f"Gemini returned invalid JSON: {exc}") from exc

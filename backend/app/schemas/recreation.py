from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.job import Job, JobBrief

# --------------------------------------------------------------------------- #
# Standard editing timeline (schema_version 1.0 and 1.1)
# --------------------------------------------------------------------------- #


class TimelineCanvas(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0, le=7680)
    height: int = Field(gt=0, le=7680)
    fps: float = Field(gt=0, le=120)
    aspect_ratio: str = Field(default="9:16", min_length=1, max_length=20)
    background: str = Field(default="#0A0A0A", max_length=20)


class TimelineTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    type: Literal["video", "captions", "overlay", "audio"]


class TimelineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["footage"] = "footage"
    footage_id: UUID
    scene_id: UUID | None = None
    storage_location: str = "supabase"
    storage_key: str | None = None
    source_start_seconds: float = Field(ge=0)
    source_end_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def _check_source_times(self) -> "TimelineSource":
        if self.source_end_seconds <= self.source_start_seconds:
            raise ValueError("source_end_seconds must be after source_start_seconds.")
        return self


class TimelineTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=0.0, ge=-1.0, le=1.0)
    y: float = Field(default=0.0, ge=-1.0, le=1.0)
    scale: float = Field(default=1.0, gt=0, le=4.0)


class TimelineZoomPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at_seconds: float = Field(ge=0)
    scale: float = Field(gt=0, le=4.0)


class TimelineTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "cut"
    duration_seconds: float = Field(default=0.0, ge=0, le=5)


class TimelineClip(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60)
    track_id: Literal["video_main"] = "video_main"
    source: TimelineSource
    timeline_start_seconds: float = Field(ge=0)
    timeline_end_seconds: float = Field(gt=0)
    fit: Literal["cover", "contain"] = "cover"
    transform: TimelineTransform = Field(default_factory=TimelineTransform)
    zoom: list[TimelineZoomPoint] = Field(default_factory=list)
    speed: float = Field(default=1.0, gt=0, le=4.0)
    volume: float = Field(default=1.0, ge=0, le=2.0)
    transition_out: TimelineTransition = Field(default_factory=TimelineTransition)

    @model_validator(mode="after")
    def _check_clip_times(self) -> "TimelineClip":
        if self.timeline_end_seconds <= self.timeline_start_seconds:
            raise ValueError("timeline_end_seconds must be after timeline_start_seconds.")
        span = self.timeline_end_seconds - self.timeline_start_seconds
        for point in self.zoom:
            if point.at_seconds > span + 0.01:
                raise ValueError("zoom point at_seconds must stay inside the clip.")
        return self


class CaptionStyle(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: str = "none"
    font_family: str = "Inter"
    font_size: int = Field(default=64, ge=8, le=300)
    font_weight: int = Field(default=800, ge=100, le=900)
    color: str = "#FFFFFF"
    stroke_color: str = "#000000"
    stroke_width: int = Field(default=4, ge=0, le=30)
    background: str | None = None
    highlight_color: str | None = Field(default="#FFD400", pattern=r"^#[0-9A-Fa-f]{6}$")
    uppercase: bool = True
    max_words_per_line: int = Field(default=3, ge=1, le=12)


class CaptionWord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str
    start: float = Field(ge=0)
    end: float = Field(ge=0)


class CaptionPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.78, ge=0, le=1)
    anchor: str = "center"


class CaptionAnimation(BaseModel):
    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, serialize_by_alias=True
    )

    in_: str = Field(default="none", alias="in")
    out: str = "none"


class CaptionHighlight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "none"
    color: str | None = None


class TimelineCaptionSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    text: str = Field(min_length=1)
    words: list[CaptionWord] = Field(default_factory=list)
    position: CaptionPosition = Field(default_factory=CaptionPosition)
    animation: CaptionAnimation = Field(default_factory=CaptionAnimation)
    highlight: CaptionHighlight = Field(default_factory=CaptionHighlight)

    @model_validator(mode="after")
    def _check_times(self) -> "TimelineCaptionSegment":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("Caption end_seconds must be after start_seconds.")
        return self


class TimelineCaptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: CaptionStyle = Field(default_factory=CaptionStyle)
    segments: list[TimelineCaptionSegment] = Field(default_factory=list)


class TimelineOverlayPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=0.08, ge=0, le=1)
    y: float = Field(default=0.07, ge=0, le=1)
    anchor: str = "top_left"


class TimelineOverlaySize(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: float = Field(default=0.18, gt=0, le=1)


class TimelineOverlay(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    asset_kind: Literal["logo", "watermark", "intro", "outro", "font"]
    brand_asset_id: UUID | None = None
    storage_key: str | None = None
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    position: TimelineOverlayPosition = Field(default_factory=TimelineOverlayPosition)
    size: TimelineOverlaySize = Field(default_factory=TimelineOverlaySize)
    opacity: float = Field(default=1.0, ge=0, le=1)


class TimelineMusic(BaseModel):
    model_config = ConfigDict(extra="forbid")

    storage_key: str | None = None
    start_seconds: float = Field(default=0.0, ge=0)
    volume: float = Field(default=0.0, ge=0, le=1)
    duck_under_voice: bool = True
    fade_in_seconds: float = Field(default=0.0, ge=0, le=10)
    fade_out_seconds: float = Field(default=0.0, ge=0, le=10)


class TimelineAudio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice_source: str = "clip_original"
    music: TimelineMusic = Field(default_factory=TimelineMusic)
    sfx: list[dict[str, Any]] = Field(default_factory=list)


class TimelineBrand(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_kit_id: UUID | None = None
    applied: list[str] = Field(default_factory=list)


class TimelineStyle(BaseModel):
    """Named style applied to a timeline (schema_version 1.1)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    family: Literal["talking_head", "tof"]
    engine: Literal["hyperframes", "python"] | None = None
    params: dict[str, Any] = Field(default_factory=dict)


class TimelineMissingSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_index: int = Field(ge=0)
    role: str = "other"
    reason: str = "no_candidates"
    semantic_query: str = ""
    visual_query: str = ""
    best_score: float | None = None


class TimelineDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0", "1.1"] = "1.0"
    duration_seconds: float = Field(gt=0)
    canvas: TimelineCanvas
    tracks: list[TimelineTrack] = Field(default_factory=list)
    clips: list[TimelineClip] = Field(min_length=1)
    captions: TimelineCaptions = Field(default_factory=TimelineCaptions)
    overlays: list[TimelineOverlay] = Field(default_factory=list)
    audio: TimelineAudio = Field(default_factory=TimelineAudio)
    brand: TimelineBrand = Field(default_factory=TimelineBrand)
    style: TimelineStyle | None = None
    missing_segments: list[TimelineMissingSegment] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_style(self) -> "TimelineDocument":
        if self.schema_version == "1.1" and self.style is None:
            raise ValueError("schema_version 1.1 requires a style block.")
        if self.schema_version == "1.0" and self.style is not None:
            raise ValueError("A style block requires schema_version 1.1.")
        return self

    @model_validator(mode="after")
    def _check_timeline(self) -> "TimelineDocument":
        ordered = sorted(self.clips, key=lambda clip: clip.timeline_start_seconds)
        previous_end = 0.0
        for clip in ordered:
            if clip.timeline_start_seconds < previous_end - 0.02:
                raise ValueError("Timeline clips must not overlap.")
            previous_end = clip.timeline_end_seconds
        if abs(self.duration_seconds - previous_end) > 0.2:
            raise ValueError("duration_seconds must match the last clip end.")
        clip_ids = [clip.id for clip in self.clips]
        if len(set(clip_ids)) != len(clip_ids):
            raise ValueError("Timeline clip ids must be unique.")
        return self


# --------------------------------------------------------------------------- #
# Matching results
# --------------------------------------------------------------------------- #


class MatchCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str
    footage_id: UUID
    scene_id: UUID | None = None
    footage_title: str
    filename: str
    footage_duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    orientation: str = "unknown"
    source_start_seconds: float = Field(ge=0)
    source_end_seconds: float = Field(gt=0)
    scene_start_seconds: float | None = None
    scene_end_seconds: float | None = None
    text_similarity: float = 0.0
    visual_similarity: float = 0.0
    duration_fit: float = 0.0
    score: float = 0.0
    unused: bool = True


class MatchSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_index: int = Field(ge=0)
    role: str = "other"
    duration_seconds: float = Field(gt=0)
    semantic_query: str = ""
    visual_query: str = ""
    selected_candidate_id: str | None = None
    missing: bool = True
    reason: str | None = None
    best_score: float | None = None
    candidates: list[MatchCandidate] = Field(default_factory=list)


class ContentMatches(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segments: list[MatchSegment] = Field(default_factory=list)
    matched_count: int = Field(default=0, ge=0)
    missing_count: int = Field(default=0, ge=0)
    text_model: str = ""
    image_model: str = ""
    matched_at: str = ""
    notes: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# API contracts
# --------------------------------------------------------------------------- #


class ContentStatus(str, Enum):
    draft = "draft"
    matching = "matching"
    ready_to_render = "ready_to_render"
    rendering = "rendering"
    review = "review"
    approved = "approved"
    exported = "exported"
    failed = "failed"


class RenderStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    ready = "ready"
    failed = "failed"
    canceled = "canceled"


class Render(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    content_item_id: UUID
    job_id: UUID | None = None
    status: RenderStatus = RenderStatus.queued
    progress: int = 0
    output_storage_key: str | None = None
    thumbnail_storage_key: str | None = None
    duration_seconds: float | None = None
    size_bytes: int | None = None
    error: str | None = None
    timeline_snapshot: dict[str, Any] = Field(default_factory=dict)
    render_options: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    job: JobBrief | None = None


class ContentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    title: str
    reference_video_id: UUID | None = None
    blueprint_id: UUID | None = None
    brand_kit_id: UUID | None = None
    timeline: dict[str, Any] = Field(default_factory=dict)
    status: ContentStatus = ContentStatus.draft
    thumbnail_storage_key: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None
    latest_render: Render | None = None
    matches: ContentMatches | None = None


class ContentListResponse(BaseModel):
    items: list[ContentItem]
    total: int


class ContentCreateRequest(BaseModel):
    project_id: UUID
    reference_video_id: UUID | None = None
    blueprint_id: UUID | None = None
    brand_kit_id: UUID | None = None
    title: str | None = Field(default=None, max_length=200)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _check_source(self) -> "ContentCreateRequest":
        if self.blueprint_id is None and self.reference_video_id is None:
            raise ValueError("Provide a blueprint_id or a reference_video_id.")
        return self


class SelectionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_index: int = Field(ge=0)
    candidate_id: str | None = Field(default=None, max_length=200)


# --------------------------------------------------------------------------- #
# Production Studio edits (Phase 7)
# --------------------------------------------------------------------------- #


class ClipEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_id: str = Field(min_length=1, max_length=60)
    source_start_seconds: float | None = Field(default=None, ge=0)
    source_end_seconds: float | None = Field(default=None, gt=0)
    volume: float | None = Field(default=None, ge=0, le=2.0)
    transition_out: TimelineTransition | None = None

    @model_validator(mode="after")
    def _check_edit(self) -> "ClipEdit":
        if (
            self.source_start_seconds is None
            and self.source_end_seconds is None
            and self.volume is None
            and self.transition_out is None
        ):
            raise ValueError("Provide at least one change for the clip.")
        if self.transition_out is not None and self.transition_out.type not in ("cut", "fade"):
            raise ValueError("transition_out.type must be 'cut' or 'fade'.")
        return self


class CaptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    text: str = Field(min_length=1, max_length=240)

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Caption text is required.")
        return cleaned

    @model_validator(mode="after")
    def _check_times(self) -> "CaptionInput":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("Caption end_seconds must be after start_seconds.")
        return self


class CaptionStyleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preset: Literal["bold_block", "word_highlight", "minimal", "none"] | None = None
    font_family: Literal["DejaVu Sans", "DejaVu Serif", "DejaVu Sans Mono"] | None = None
    font_size: int | None = Field(default=None, ge=8, le=300)
    font_weight: int | None = Field(default=None, ge=100, le=900)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    stroke_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    stroke_width: int | None = Field(default=None, ge=0, le=30)
    background: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    highlight_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    uppercase: bool | None = None
    max_words_per_line: int | None = Field(default=None, ge=1, le=12)

    def has_changes(self) -> bool:
        return bool(self.model_fields_set)


class TimelineEdits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_edits: list[ClipEdit] | None = Field(default=None, min_length=1, max_length=60)
    captions: list[CaptionInput] | None = Field(default=None, max_length=100)
    caption_style: CaptionStyleUpdate | None = None

    @model_validator(mode="after")
    def _check_edits(self) -> "TimelineEdits":
        if self.clip_edits is None and self.captions is None and self.caption_style is None:
            raise ValueError("Provide a clip edit, captions or a caption style change.")
        if self.clip_edits is not None:
            ids = [item.clip_id for item in self.clip_edits]
            if len(set(ids)) != len(ids):
                raise ValueError("Provide one edit per clip.")
        return self


class ContentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    selections: list[SelectionUpdate] | None = None
    brand_kit_id: UUID | None = None
    timeline_edits: TimelineEdits | None = None

    @field_validator("title")
    @classmethod
    def _trim_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A title is required.")
        return cleaned

    @field_validator("selections")
    @classmethod
    def _check_selections(
        cls, value: list[SelectionUpdate] | None
    ) -> list[SelectionUpdate] | None:
        if value is None:
            return None
        if not value:
            raise ValueError("Provide at least one selection to update.")
        indexes = [item.segment_index for item in value]
        if len(set(indexes)) != len(indexes):
            raise ValueError("Provide one update per segment.")
        return value

    def has_changes(self) -> bool:
        return bool(self.model_fields_set)


class MatchContentResponse(BaseModel):
    content_item_id: UUID
    job: Job


class RenderContentRequest(BaseModel):
    preview: bool = False


class RenderContentResponse(BaseModel):
    render: Render
    job: Job


class RenderRetryResponse(BaseModel):
    render: Render
    job: Job


class RenderListResponse(BaseModel):
    items: list[Render]
    total: int

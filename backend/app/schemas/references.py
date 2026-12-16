from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.footage import ALLOWED_UPLOAD_EXTENSIONS, UploadTarget
from app.schemas.job import Job, JobBrief

ScreenPosition = Literal["left", "center", "right", "unknown"]
EnergyLevel = Literal["low", "medium", "high"]
TargetOrientation = Literal["portrait", "landscape", "square", "any"]


class ReferenceAnalysisStatus(str, Enum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class ReferenceOrientation(str, Enum):
    landscape = "landscape"
    portrait = "portrait"
    square = "square"
    unknown = "unknown"


class BlueprintStatus(str, Enum):
    draft = "draft"
    ready = "ready"
    failed = "failed"


# --------------------------------------------------------------------------- #
# Blueprint document (schema_version 1.0)
# --------------------------------------------------------------------------- #


class BlueprintCanvas(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width: int = Field(gt=0)
    height: int = Field(gt=0)
    fps: float = Field(gt=0)
    aspect_ratio: str = Field(min_length=1, max_length=20)


class BlueprintSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = ""
    hook: str = ""
    conclusion: str = ""
    structure: list[str] = Field(default_factory=list)


class BlueprintPacing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cuts_per_minute: float = Field(ge=0)
    median_cut_seconds: float = Field(ge=0)
    opening_cut_seconds: float = Field(ge=0)


class BlueprintFraming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: str = "unknown"
    screen_position: ScreenPosition = "unknown"
    headroom: float | None = Field(default=None, ge=0, le=1.5)
    face_coverage: float | None = Field(default=None, ge=0, le=1)


class BlueprintCameraMotion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "static"
    intensity: float = Field(default=0.0, ge=0, le=1)


class BlueprintZoom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_scale: float = Field(default=1.0, gt=0)
    end_scale: float = Field(default=1.0, gt=0)


class BlueprintTransition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: str = "cut"
    duration_seconds: float = Field(default=0.0, ge=0)


class BlueprintTextPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.75, ge=0, le=1)


class BlueprintTextFont(BaseModel):
    model_config = ConfigDict(extra="forbid")

    family_class: str = "bold_sans"
    uppercase: bool = True
    size_ratio: float = Field(default=0.07, ge=0.01, le=0.5)


class BlueprintOnScreenText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=500)
    role: str = "other"
    position: BlueprintTextPosition = Field(default_factory=BlueprintTextPosition)
    font: BlueprintTextFont = Field(default_factory=BlueprintTextFont)
    animation: str = "none"
    color: str = "#FFFFFF"
    highlight_color: str | None = None
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)

    @model_validator(mode="after")
    def _check_timing(self) -> "BlueprintOnScreenText":
        if self.end_seconds <= self.start_seconds:
            raise ValueError("On-screen text end_seconds must be after start_seconds.")
        return self


class BlueprintSegmentAudio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speech: bool = False
    music: bool = False
    beat_markers: list[float] = Field(default_factory=list)
    sfx: list[dict[str, Any]] = Field(default_factory=list)


class BlueprintSegmentContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: str = ""
    role: str = "other"


class ReplacementRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    semantic_query: str = Field(min_length=1, max_length=500)
    visual_query: str = Field(min_length=1, max_length=500)
    must_include: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    orientation: TargetOrientation = "any"
    min_source_seconds: float = Field(gt=0)
    energy: EnergyLevel = "medium"


class BlueprintSegment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    start_seconds: float = Field(ge=0)
    end_seconds: float = Field(gt=0)
    duration_seconds: float = Field(gt=0)
    shot_type: str = "other"
    framing: BlueprintFraming
    camera_motion: BlueprintCameraMotion
    zoom: BlueprintZoom
    transition_in: BlueprintTransition
    transition_out: BlueprintTransition
    on_screen_text: list[BlueprintOnScreenText] = Field(default_factory=list)
    audio: BlueprintSegmentAudio
    content: BlueprintSegmentContent
    replacement_requirement: ReplacementRequirement
    measured: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_times(self) -> "BlueprintSegment":
        span = self.end_seconds - self.start_seconds
        if span <= 0:
            raise ValueError("Segment end_seconds must be after start_seconds.")
        if abs(span - self.duration_seconds) > 0.05:
            raise ValueError("Segment duration_seconds must match start and end seconds.")
        return self


class BlueprintCaptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    present: bool = False
    style: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""


class BlueprintAudioSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    has_voiceover: bool = False
    music_bpm: float | None = Field(default=None, ge=0)
    music_style: str | None = None
    sfx_count: int = Field(default=0, ge=0)
    background_audio_present: bool = False
    background_db: float | None = None


class BlueprintDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    duration_seconds: float = Field(gt=0)
    canvas: BlueprintCanvas
    summary: BlueprintSummary
    pacing: BlueprintPacing
    segments: list[BlueprintSegment] = Field(min_length=1)
    captions: BlueprintCaptions
    audio_summary: BlueprintAudioSummary
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_indices(self) -> "BlueprintDocument":
        if [segment.index for segment in self.segments] != list(range(len(self.segments))):
            raise ValueError("Blueprint segments must be indexed 0..n-1 in order.")
        return self


# --------------------------------------------------------------------------- #
# API contracts
# --------------------------------------------------------------------------- #


class BlueprintBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    reference_video_id: UUID
    project_id: UUID | None = None
    name: str
    schema_version: str
    version: int
    status: BlueprintStatus = BlueprintStatus.ready
    is_template: bool = False
    created_at: datetime
    updated_at: datetime


class EditBlueprint(BlueprintBrief):
    blueprint: BlueprintDocument


class BlueprintUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    is_template: bool | None = None

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A blueprint name is required.")
        return cleaned

    def has_changes(self) -> bool:
        return bool(self.model_fields_set)


class ReferenceVideo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    title: str | None = None
    platform: str = "upload"
    source_url: str | None = None
    source_video_id: str | None = None
    storage_location: str
    original_storage_key: str | None = None
    proxy_storage_key: str | None = None
    thumbnail_storage_key: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    content_sha256: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    orientation: ReferenceOrientation = ReferenceOrientation.unknown
    analysis_status: ReferenceAnalysisStatus = ReferenceAnalysisStatus.pending
    analysis_error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None
    latest_blueprint: BlueprintBrief | None = None


class ReferenceListResponse(BaseModel):
    items: list[ReferenceVideo]
    total: int


class ReferenceUploadRequest(BaseModel):
    project_id: UUID
    filename: str = Field(min_length=1, max_length=500)
    size_bytes: int = Field(gt=0)
    mime_type: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=300)

    @field_validator("filename")
    @classmethod
    def _clean_filename(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/").split("/")[-1].strip()
        if not cleaned:
            raise ValueError("A file name is required.")
        if not cleaned.lower().endswith(ALLOWED_UPLOAD_EXTENSIONS):
            raise ValueError("Unsupported file type. Use MP4, MOV, WebM, MKV or M4V.")
        return cleaned

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ReferenceUploadResponse(BaseModel):
    reference: ReferenceVideo
    upload: UploadTarget


class CompleteReferenceUploadResponse(BaseModel):
    reference: ReferenceVideo


class AnalyzeReferenceResponse(BaseModel):
    reference_video_id: UUID
    job: Job

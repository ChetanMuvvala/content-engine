from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import Job, JobBrief


class StyleFamily(str, Enum):
    talking_head = "talking_head"
    tof = "tof"


class StyleEngine(str, Enum):
    hyperframes = "hyperframes"
    python = "python"


class StylePreviewInfo(BaseModel):
    """What the style menu can show for one style today.

    The live preview fields are the contract for the short preview rendered
    from the user's chosen video once that style engine is built.
    """

    model_config = ConfigDict(extra="forbid")

    sample_kind: Literal["reference_video", "none"] = "none"
    has_reference_video: bool = False
    has_poster: bool = False
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    live_preview: bool = False
    live_preview_seconds: float = Field(default=4.0, ge=2.0, le=8.0)
    live_preview_max_edge: int = Field(default=540, ge=240, le=1920)


class StyleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=80)
    family: StyleFamily
    engine: StyleEngine
    tagline: str
    description: str
    features: list[str]
    inputs: list[str]
    built: bool = False
    source: str
    preview: StylePreviewInfo


class StyleListResponse(BaseModel):
    items: list[StyleSummary]
    total: int


class StylePreviewStatus(str, Enum):
    queued = "queued"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class StylePreview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID
    footage_id: UUID
    style_id: str
    job_id: UUID | None = None
    status: StylePreviewStatus = StylePreviewStatus.queued
    progress: int = 0
    storage_key: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    plan: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None


ALLOWED_STYLE_OPTION_KEYS = {"word", "title", "place"}


class StylePreviewRequest(BaseModel):
    footage_id: UUID
    song_id: UUID | None = None
    options: dict[str, str] = Field(default_factory=dict)

    @field_validator("options")
    @classmethod
    def _clean_options(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for key, raw in value.items():
            if key not in ALLOWED_STYLE_OPTION_KEYS:
                raise ValueError(f"Unknown style option: {key}.")
            text = str(raw or "").strip()
            if not text:
                continue
            if len(text) > 80:
                raise ValueError("Style text must be 80 characters or fewer.")
            cleaned[key] = text
        return cleaned


class StyleSongStatus(str, Enum):
    uploading = "uploading"
    ready = "ready"
    failed = "failed"


class StyleSong(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    mime_type: str | None = None
    size_bytes: int | None = None
    status: StyleSongStatus = StyleSongStatus.uploading
    duration_seconds: float | None = None
    bpm: float | None = None
    beats: list[float] = Field(default_factory=list)
    downbeats: list[float] = Field(default_factory=list)
    error: str | None = None
    created_at: datetime
    updated_at: datetime


class StyleSongCreateRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)
    mime_type: str | None = Field(default=None, max_length=120)


class StyleSongUploadTarget(BaseModel):
    url: str
    method: str = "PUT"
    headers: dict[str, str] = Field(default_factory=dict)
    expires_in_seconds: int
    storage_key: str


class StyleSongUploadResponse(BaseModel):
    song: StyleSong
    upload: StyleSongUploadTarget


class StyleRecipeAlternate(BaseModel):
    style_id: str
    style_name: str
    score: float


class StyleRecipe(BaseModel):
    blueprint_id: UUID | None = None
    style_id: str
    style_name: str
    family: StyleFamily
    engine: StyleEngine
    confidence: float = Field(ge=0, le=1)
    reasons: list[str]
    params: dict[str, Any]
    alternates: list[StyleRecipeAlternate]


class StylePreviewJobResponse(BaseModel):
    preview: StylePreview
    job: Job


class StyleEditRequest(BaseModel):
    footage_id: UUID
    song_id: UUID | None = None
    options: dict[str, str] = Field(default_factory=dict)
    cut_dead_space: bool = True
    title: str | None = Field(default=None, max_length=120)

    @field_validator("options")
    @classmethod
    def _clean_options(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for key, raw in value.items():
            if key not in ALLOWED_STYLE_OPTION_KEYS:
                raise ValueError(f"Unknown style option: {key}.")
            text = str(raw or "").strip()
            if not text:
                continue
            if len(text) > 80:
                raise ValueError("Style text must be 80 characters or fewer.")
            cleaned[key] = text
        return cleaned

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class StyleEdit(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID
    footage_id: UUID
    style_id: str
    song_id: UUID | None = None
    job_id: UUID | None = None
    title: str
    options: dict[str, str] = Field(default_factory=dict)
    cut_dead_space: bool = True
    status: StylePreviewStatus = StylePreviewStatus.queued
    progress: int = 0
    storage_key: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    plan: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None


class StyleEditJobResponse(BaseModel):
    edit: StyleEdit
    job: Job


class StyleEditListResponse(BaseModel):
    items: list[StyleEdit]
    total: int

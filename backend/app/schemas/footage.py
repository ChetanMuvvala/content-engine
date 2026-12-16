from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import Job, JobBrief

ALLOWED_UPLOAD_EXTENSIONS = (".mp4", ".mov", ".webm", ".mkv", ".m4v")


class FootageStatus(str, Enum):
    pending = "pending"
    processing = "processing"
    ready = "ready"
    failed = "failed"


class FootageOrientation(str, Enum):
    landscape = "landscape"
    portrait = "portrait"
    square = "square"
    unknown = "unknown"


class FootageSourceType(str, Enum):
    upload = "upload"
    google_drive = "google_drive"
    clip = "clip"


class FootageAsset(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID
    folder_id: UUID | None = None
    parent_footage_id: UUID | None = None
    source_type: FootageSourceType
    filename: str
    mime_type: str | None = None
    size_bytes: int | None = None
    content_sha256: str | None = None
    source_file_id: str | None = None
    storage_location: str
    original_storage_key: str | None = None
    proxy_storage_key: str | None = None
    thumbnail_storage_key: str | None = None
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    orientation: FootageOrientation = FootageOrientation.unknown
    status: FootageStatus
    processing_error: str | None = None
    title: str | None = None
    description: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    language: str | None = None
    transcript_text: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None


class FootageListResponse(BaseModel):
    items: list[FootageAsset]
    total: int


class UploadRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    size_bytes: int = Field(gt=0)
    mime_type: str | None = Field(default=None, max_length=120)

    @field_validator("filename")
    @classmethod
    def _clean_filename(cls, value: str) -> str:
        cleaned = value.strip().replace("\\", "/").split("/")[-1].strip()
        if not cleaned:
            raise ValueError("A file name is required.")
        if not cleaned.lower().endswith(ALLOWED_UPLOAD_EXTENSIONS):
            raise ValueError(
                "Unsupported file type. Use MP4, MOV, WebM, MKV or M4V."
            )
        return cleaned


class UploadTarget(BaseModel):
    url: str
    method: str = "PUT"
    headers: dict[str, str] = Field(default_factory=dict)
    expires_in_seconds: int
    storage_key: str


class UploadResponse(BaseModel):
    asset: FootageAsset
    upload: UploadTarget


class CompleteUploadResponse(BaseModel):
    asset: FootageAsset
    job: Job | None = None


class FootageUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    category: str | None = Field(default=None, max_length=60)
    tags: list[str] | None = Field(default=None, max_length=30)

    @field_validator("title", "description", "category")
    @classmethod
    def _trim(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("tags")
    @classmethod
    def _clean_tags(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned: list[str] = []
        for item in value:
            tag = item.strip().lower()[:50]
            if tag and tag not in cleaned:
                cleaned.append(tag)
        return cleaned

    def has_changes(self) -> bool:
        return bool(self.model_fields_set)


class FootageScene(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    footage_id: UUID
    scene_index: int
    start_seconds: float
    end_seconds: float
    description: str | None = None
    shot_type: str | None = None
    camera_motion: str | None = None
    thumbnail_storage_key: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ScenesResponse(BaseModel):
    items: list[FootageScene]
    total: int


class TranscriptSegment(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    footage_id: UUID
    segment_index: int
    start_seconds: float
    end_seconds: float
    text: str
    words: list[dict[str, Any]] = Field(default_factory=list)
    language: str | None = None
    created_at: datetime


class TranscriptResponse(BaseModel):
    footage_id: UUID
    language: str | None = None
    text: str | None = None
    items: list[TranscriptSegment]
    total: int


class SearchResultItem(FootageAsset):
    similarity: float


class SearchResponse(BaseModel):
    query: str
    semantic: bool
    items: list[SearchResultItem]
    total: int

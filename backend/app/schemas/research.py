from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import Job, JobBrief
from app.schemas.references import ReferenceVideo

ResearchPlatform = Literal["youtube", "instagram", "tiktok"]
OutlierLabel = Literal["outlier", "above_average", "normal", "unrated"]
VideoSort = Literal["outlier", "views", "date"]


class Creator(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    platform: ResearchPlatform = "youtube"
    platform_account_id: str
    handle: str | None = None
    display_name: str | None = None
    profile_url: str | None = None
    avatar_url: str | None = None
    follower_count: int | None = None
    median_views: int | None = None
    median_engagement_rate: float | None = None
    status: str = "active"
    last_synced_at: datetime | None = None
    sync_error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    video_count: int = 0
    job: JobBrief | None = None


class CreatorListResponse(BaseModel):
    items: list[Creator]
    total: int


class CreatorAddRequest(BaseModel):
    project_id: UUID
    account: str = Field(min_length=1, max_length=400)

    @field_validator("account")
    @classmethod
    def _clean_account(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a channel handle, URL or name.")
        return cleaned


class CreatorSyncResponse(BaseModel):
    creator_id: UUID
    job: Job


class CreatorBrief(BaseModel):
    id: UUID
    platform: ResearchPlatform = "youtube"
    handle: str | None = None
    display_name: str | None = None
    profile_url: str | None = None
    avatar_url: str | None = None
    follower_count: int | None = None
    median_views: int | None = None


class ResearchVideo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    creator_id: UUID
    platform: ResearchPlatform
    platform_video_id: str
    url: str | None = None
    title: str | None = None
    description: str | None = None
    thumbnail_url: str | None = None
    published_at: datetime | None = None
    duration_seconds: float | None = None
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    engagement_rate: float | None = None
    outlier_score: float | None = None
    outlier_label: OutlierLabel = "unrated"
    metrics_collected_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    creator: CreatorBrief
    saved: bool = False


class ResearchStats(BaseModel):
    creators: int = 0
    videos: int = 0
    outliers: int = 0
    above_average: int = 0


class VideoListResponse(BaseModel):
    items: list[ResearchVideo]
    total: int
    stats: ResearchStats


class ImportVideoRequest(BaseModel):
    project_id: UUID
    url: str = Field(min_length=5, max_length=500)

    @field_validator("url")
    @classmethod
    def _clean_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Enter a YouTube video link.")
        return cleaned


class ImportVideoResponse(BaseModel):
    video: ResearchVideo
    creator: Creator
    job: Job | None = None


class VideoReferenceRequest(BaseModel):
    project_id: UUID


class VideoReferenceResponse(BaseModel):
    reference: ReferenceVideo

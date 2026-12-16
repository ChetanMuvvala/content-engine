from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.job import Job, JobBrief

Platform = Literal["youtube", "instagram", "tiktok", "other"]
PublishPlatform = Literal["youtube", "instagram", "tiktok"]
PublicationStatus = Literal["scheduled", "publishing", "published", "failed", "canceled"]
CommentStatus = Literal["new", "replied", "ignored"]
PrivacyStatus = Literal["private", "unlisted", "public"]


class ConnectResponse(BaseModel):
    provider: str
    authorize_url: str


class PerformanceSnapshotCreate(BaseModel):
    content_item_id: UUID
    platform: Platform = "other"
    url: str | None = Field(default=None, max_length=500)
    views: int | None = Field(default=None, ge=0)
    likes: int | None = Field(default=None, ge=0)
    comments: int | None = Field(default=None, ge=0)
    shares: int | None = Field(default=None, ge=0)
    saves: int | None = Field(default=None, ge=0)
    captured_at: datetime | None = None

    @field_validator("url")
    @classmethod
    def _clean_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Enter a full link that starts with http:// or https://.")
        return cleaned

    @field_validator("captured_at")
    @classmethod
    def _require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("captured_at must include a timezone.")
        return value


class PerformanceSnapshot(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    content_item_id: UUID | None = None
    platform: Platform
    platform_post_id: str | None = None
    url: str | None = None
    published_at: datetime | None = None
    captured_at: datetime
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    engagement_rate: float | None = None
    source: str = "manual"
    raw_metrics: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class PerformanceSyncRequest(BaseModel):
    content_item_id: UUID | None = None
    platform: PublishPlatform = "youtube"


class PerformanceSyncResponse(BaseModel):
    job: Job
    publications: int


class PublicationScheduleRequest(BaseModel):
    content_item_id: UUID
    platform: PublishPlatform = "youtube"
    render_id: UUID | None = None
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=5000)
    privacy: PrivacyStatus = "private"
    made_for_kids: bool = False
    scheduled_for: datetime | None = None

    @field_validator("title", "description")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        return value.strip()

    @field_validator("scheduled_for")
    @classmethod
    def _require_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("scheduled_for must include a timezone.")
        return value


class Publication(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    content_item_id: UUID
    render_id: UUID | None = None
    platform: PublishPlatform
    status: PublicationStatus
    scheduled_for: datetime
    published_at: datetime | None = None
    title: str
    description: str = ""
    privacy: PrivacyStatus = "private"
    made_for_kids: bool = False
    external_post_id: str | None = None
    url: str | None = None
    error: str | None = None
    job_id: UUID | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    content_title: str | None = None
    job: JobBrief | None = None


class PublicationScheduleResponse(BaseModel):
    publication: Publication
    job: Job


class PublicationListResponse(BaseModel):
    items: list[Publication]
    total: int


class Comment(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    content_item_id: UUID | None = None
    publication_id: UUID | None = None
    platform: PublishPlatform
    platform_comment_id: str
    platform_parent_id: str | None = None
    author_name: str | None = None
    author_channel_id: str | None = None
    text: str
    like_count: int | None = None
    published_at: datetime | None = None
    status: CommentStatus = "new"
    reply_text: str | None = None
    replied_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    content_title: str | None = None


class CommentListResponse(BaseModel):
    items: list[Comment]
    total: int


class CommentSyncRequest(BaseModel):
    content_item_id: UUID | None = None


class CommentSyncResponse(BaseModel):
    job: Job
    publications: int


class CommentReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Write a reply first.")
        return cleaned


class InsightsSummary(BaseModel):
    content_items: int = 0
    published_posts: int = 0
    tracked_posts: int = 0
    snapshots: int = 0
    total_views: int = 0
    total_likes: int = 0
    total_comments: int = 0
    total_shares: int = 0
    total_saves: int = 0
    engagement_rate: float | None = None


class PlatformInsight(BaseModel):
    platform: str
    posts: int = 0
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    engagement_rate: float | None = None
    last_captured_at: datetime | None = None


class TopContentInsight(BaseModel):
    content_item_id: UUID
    title: str
    platform: str
    url: str | None = None
    views: int = 0
    likes: int = 0
    comments: int = 0
    shares: int = 0
    saves: int = 0
    engagement_rate: float | None = None
    captured_at: datetime | None = None
    published_at: datetime | None = None
    hook: str | None = None
    template_name: str | None = None


class TemplateInsight(BaseModel):
    blueprint_id: UUID | None = None
    name: str
    posts: int = 0
    views: int = 0
    engagement_rate: float | None = None


class HookInsight(BaseModel):
    hook: str
    content_item_id: UUID
    title: str
    platform: str
    views: int = 0
    engagement_rate: float | None = None


class ResearchVideoInsight(BaseModel):
    id: UUID
    title: str | None = None
    creator: str | None = None
    views: int | None = None
    outlier_score: float | None = None
    url: str | None = None


class ResearchInsight(BaseModel):
    creators: int = 0
    videos: int = 0
    outliers: int = 0
    top_videos: list[ResearchVideoInsight] = Field(default_factory=list)


class InsightsResponse(BaseModel):
    summary: InsightsSummary
    platforms: list[PlatformInsight] = Field(default_factory=list)
    top_content: list[TopContentInsight] = Field(default_factory=list)
    top_templates: list[TemplateInsight] = Field(default_factory=list)
    top_hooks: list[HookInsight] = Field(default_factory=list)
    research: ResearchInsight = Field(default_factory=ResearchInsight)
    generated_at: datetime

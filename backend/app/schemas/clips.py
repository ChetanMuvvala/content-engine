from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.job import Job, JobBrief


class ClipContentType(str, Enum):
    hook = "hook"
    educational = "educational"
    story = "story"
    reaction = "reaction"
    cta = "cta"
    insight = "insight"
    other = "other"


class SuggestedClipStatus(str, Enum):
    suggested = "suggested"
    approved = "approved"
    rejected = "rejected"


class SuggestedClip(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID
    source_footage_id: UUID
    footage_id: UUID | None = None
    start_seconds: float
    end_seconds: float
    title: str
    description: str | None = None
    content_type: ClipContentType = ClipContentType.other
    transcript_excerpt: str | None = None
    score: float | None = None
    rationale: str | None = None
    status: SuggestedClipStatus
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    job: JobBrief | None = None


class SuggestedClipListResponse(BaseModel):
    items: list[SuggestedClip]
    total: int


class SuggestClipsResponse(BaseModel):
    source_footage_id: UUID
    job: Job


class ApproveSuggestedClipResponse(BaseModel):
    clip: SuggestedClip
    job: Job | None = None

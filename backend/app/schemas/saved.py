from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SavedItemType = Literal[
    "reference_video",
    "outlier_video",
    "edit_blueprint",
    "content_idea",
    "editing_template",
]


class SavedItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    item_type: SavedItemType
    title: str
    notes: str | None = None
    reference_video_id: UUID | None = None
    creator_video_id: UUID | None = None
    edit_blueprint_id: UUID | None = None
    content_item_id: UUID | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class SavedCreateRequest(BaseModel):
    project_id: UUID | None = None
    item_type: SavedItemType
    title: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=2000)
    reference_video_id: UUID | None = None
    creator_video_id: UUID | None = None
    edit_blueprint_id: UUID | None = None
    content_item_id: UUID | None = None
    data: dict[str, Any] = Field(default_factory=dict)


class SavedListResponse(BaseModel):
    items: list[SavedItem]
    total: int

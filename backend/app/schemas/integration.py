from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.job import Job


class IntegrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    provider: str
    status: Literal["connected", "disconnected", "error"]
    account_label: str | None = None
    scopes: list[str] = Field(default_factory=list)
    connected_at: datetime | None = None
    updated_at: datetime


class IntegrationListResponse(BaseModel):
    items: list[IntegrationOut]


class DriveAuthorizeResponse(BaseModel):
    authorize_url: str


class DriveFolderEntry(BaseModel):
    id: str
    name: str


class DriveFolderBrowseResponse(BaseModel):
    parent_id: str
    items: list[DriveFolderEntry]


class DriveFolderCreate(BaseModel):
    folder_id: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=500)
    path: str | None = Field(default=None, max_length=1000)


class DriveFolder(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID
    provider: str
    provider_folder_id: str
    name: str | None = None
    path: str | None = None
    sync_enabled: bool
    last_scanned_at: datetime | None = None
    last_synced_at: datetime | None = None
    metadata: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class DriveFolderListResponse(BaseModel):
    items: list[DriveFolder]


class DriveFolderAddResponse(BaseModel):
    folder: DriveFolder
    job: Job

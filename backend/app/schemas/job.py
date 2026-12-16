from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class JobStatus(str, Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    canceled = "canceled"


class JobBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    status: JobStatus
    progress: int
    error: str | None = None


class Job(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    project_id: UUID | None = None
    kind: str
    status: JobStatus
    progress: int
    attempts: int
    max_attempts: int
    dedupe_key: str | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None
    payload: dict[str, Any] = {}
    result: dict[str, Any] | None = None
    error: str | None = None
    worker_id: str | None = None
    locked_at: datetime | None = None
    run_after: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class JobListResponse(BaseModel):
    items: list[Job]
    total: int
